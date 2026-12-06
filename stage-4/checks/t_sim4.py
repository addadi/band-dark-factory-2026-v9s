"""Stage-4 scenario driver: Sim3's day plus cancellations (customers cancel orders that are, or no longer are, placed), couriers going offline (idle, or
right after a stop), undone reports (taken back after a delay, with orders dispatched in between) and two-restaurant orders (three stops, either pickup
first, money, eta, as_of). Independent model of every view: orders (also as_of), summary (also as_of: cancelled, value), ledger, couriers, eta. Every response
is replayed (lib.replay: placed-only dispatch, offline never dispatched, must-start after undo, exact stops incl. second_pickup)."""
import random, heapq
from lib import *
from t_sim3 import Sim3, RLOC, dist, TR1, TR2
from t_s4 import cancel, offline, undo

OTHER = {"r1": ("r3", "r3", "r3", "r2"), "r3": ("r1", "r1", "r1", "r2"), "r2": ("r1", "r3")}

class Sim4(Sim3):
    def __init__(self, seed, caps, pcancel=0.2, poff=0.05, pundo=0.15, ptwo=0.3, **kw):
        Sim3.__init__(self, seed, caps, **kw)
        self.pcancel, self.poff, self.pundo, self.ptwo = pcancel, poff, pundo, ptwo
        self.undo_pending = {}; self.lastrep = {}; self.offline = set()
        self.ncancel = self.noff = self.nundo = self.ntwo = self.ntoolate = self.nreturned = 0

    def stop_loc(self, first):
        o = self.orders[first["order_id"]]
        if first["action"] == "second_pickup": return (RLOC[o["rid2"]][0], RLOC[o["rid2"]][1])
        return (RLOC[o["rid"]][0], RLOC[o["rid"]][1]) if first["action"] == "pickup" else o["drop"]

    def apply_returns(self, ret, at):
        for oid in ret:
            x = self.orders[oid]
            need(x["dispatched_at"] is not None and x["picked_up_at"] is None and x["picked2_at"] is None, "service returned %s to placed but the model had it %s" % (oid, x))
            x["log"][-1][2] = at; x["dispatched_at"] = None; x["courier"] = None; self.nreturned += 1

    def ready_of(self, st, o): return o["ready2"] if st["action"] == "second_pickup" else o["ready_at"]

    # ---- bookkeeping after every response
    def after(self, t, r, own=None):
        need(r[0] in (200, 201), "response %s %s" % (r[0], r[1]))
        self.latest = max(self.latest, t); self.nresp += 1
        for d in r[1]["dispatches"]:
            x = self.orders[d["order_id"]]
            x["dispatched_at"] = self.latest; x["courier"] = d["courier_id"]; x["log"].append([d["courier_id"], self.latest, None])
        m = replay_model()
        need(m["enabled"], "replay model unavailable")
        for c, route in m["route"].items():
            if c in self.undo_pending:
                if c == own: self.leave[c] = self.latest
                continue
            if not route:
                self.sched[c] = None; continue
            first = route[0]; key = (first["order_id"], first["action"])
            if self.sched[c] and self.sched[c][1] == key and c != own: continue
            if self.sched[c] is None or c == own: self.leave[c] = self.latest
            o = self.orders[first["order_id"]]
            tgt = self.stop_loc(first)
            arrive = self.leave[c] + self.rate(self.leave[c]) * dist(self.loc[c], tgt)
            when = max(arrive, self.ready_of(first, o)) if first["action"] != "dropoff" else arrive
            send = when
            if self.rnd.random() < self.late_p:
                send = when + self.rnd.randrange(1, 400); self.nlate += 1
            self.sched[c] = (self.push(send, "report", (c, key, when)), key)
        self.check_inv4(self.latest)

    def check_inv4(self, t):
        m = replay_model()
        idle = [c for c, h in m["held"].items() if not h and self.on_shift(c, t) and c not in m["off"]]
        if idle:
            for oid, x in self.orders.items():
                need(not (x["dispatched_at"] is None and x["cancelled_at"] is None and x["promised_by"] < t),
                     "§1.4 on-shift online courier(s) %s idle at %s while %s is undispatched past promised_by %s" % (idle[:2], t, oid, x["promised_by"]))

    def place_order(self, t, rid, drop, price, cust, sched_extra, rid2, cdel):
        extra = {"scheduled_for": t + RLOC[rid][2] + sched_extra} if sched_extra is not None else None
        if rid2: extra = dict(extra or {}, second_restaurant_id=rid2)
        r = place(t, rid=rid, drop=drop, price=price, cust=cust, extra=extra)
        if r[0] == 409:
            err(r, 409, "no_capacity"); self.refused += 1; return
        need(r[0] == 201, "order %s %s" % (r[0], r[1]))
        o = r[1]["order"]
        ready = t + RLOC[rid][2] + (sched_extra or 0)
        ready2 = (ready if sched_extra is not None else t + RLOC[rid2][2]) if rid2 else None
        rd = max(ready, ready2) if rid2 else ready
        if rid2: prom = rd + self.rate(rd) * dist(RLOC[rid][:2], RLOC[rid2][:2]) + self.rate(rd) * dist(RLOC[rid2][:2], drop) + 900; self.ntwo += 1
        else: prom = rd + self.rate(rd) * dist(RLOC[rid][:2], drop) + 900
        need(o["ready_at"] == ready and o["promised_by"] == prom and o["placed_at"] == t and o["scheduled_for"] == (ready if sched_extra is not None else None)
             and o["second_restaurant_id"] == rid2 and o["second_ready_at"] == ready2 and o["second_picked_up_at"] is None and o["cancelled_at"] is None,
             "order fields %s (ready_at %s second %s %s promised_by %s)" % (o, ready, rid2, ready2, prom))
        if sched_extra is not None: self.nsched += 1
        self.orders[o["order_id"]] = {"rid": rid, "rid2": rid2, "ready2": ready2, "drop": drop, "price": price, "ready_at": ready, "promised_by": prom, "placed_at": t,
                                      "cust": cust, "dispatched_at": None, "picked_up_at": None, "picked2_at": None, "delivered_at": None, "courier": None,
                                      "cancelled_at": None, "log": []}
        self.pay[o["order_id"]] = 0
        need(o["status"] == ("dispatched" if any(d["order_id"] == o["order_id"] for d in r[1]["dispatches"]) else "placed"), "order status vs dispatches")
        self.after(t, r)
        e = self.etas().get(o["order_id"])
        need(o["eta"] == e, "eta of the order in its own response: %s expected %s (%s)" % (o["eta"], e, o))
        if cdel is not None: self.push(t + cdel, "cancel", o["order_id"])

    def do_cancel(self, t, oid):
        x = self.orders[oid]
        r = cancel(oid, t, token=utok(x["cust"]))
        if x["dispatched_at"] is not None:
            err(r, 409, "too_late"); self.ntoolate += 1; return
        need(r[0] == 200 and set(r[1]) == {"order", "dispatches", "routes"} and r[1]["order"]["status"] == "cancelled" and r[1]["order"]["cancelled_at"] == t,
             "cancel of a placed order %s at %s: %s %s" % (oid, t, r[0], r[1]))
        x["cancelled_at"] = t; self.ncancel += 1
        self.after(t, r)

    def go_offline(self, t, c):
        r = offline(int(c[1:]), t)
        need(r[0] == 200 and set(r[1]) == {"courier", "dispatches", "routes"} and r[1]["courier"]["offline"] is True, "offline %s at %s: %s %s" % (c, t, r[0], r[1]))
        self.offline.add(c); self.noff += 1
        self.apply_returns(replay_model()["lastret"], t)
        self.sched[c] = None
        self.after(t, r, own=c)
        self.check_courier(c, r[1]["courier"])

    def check_courier(self, c, cr):
        m = replay_model()
        need(cr["route"] == m["route"][c] and cr["order_ids"] == m["held"][c], "courier %s shown after the report differs from model: %s" % (c, cr))
        need((cr["location"]["x"], cr["location"]["y"]) == self.loc[c] and cr["delivered_count"] == self.delivered_count[c] and cr["offline"] == (c in self.offline),
             "courier location/delivered_count/offline %s vs %s %s %s" % (cr, self.loc[c], self.delivered_count[c], c in self.offline))

    def do_report(self, t, c, key, token, at):
        if not self.sched[c] or self.sched[c][0] != token: return
        oid, action = key
        o = self.orders[oid]
        tgt = self.stop_loc({"order_id": oid, "action": action})
        ev = {"pickup": "picked_up", "second_pickup": "second_picked_up", "dropoff": "delivered"}[action]
        snap = {"loc": self.loc[c], "board": list(self.board[c]), "pay": {b: self.pay[b] for b in set(self.board[c]) | {oid}}, "dc": self.delivered_count[c],
                "oid": oid, "ev": ev}
        r = report(int(c[1:]), ev, oid, at)
        need(r[0] == 200 and set(r[1]) == {"courier", "dispatches", "routes"}, "report %s %s at %s (clock %s): %s" % (ev, oid, at, self.latest, r[1]))
        blocks = dist(self.loc[c], tgt)
        for b in self.board[c]: self.pay[b] += 10 * blocks // len(self.board[c])
        self.loc[c] = tgt
        if action == "pickup":
            if oid not in self.board[c]: self.board[c].append(oid)
            o["picked_up_at"] = at
        elif action == "second_pickup":
            if oid not in self.board[c]: self.board[c].append(oid)
            o["picked2_at"] = at
        else:
            self.board[c].remove(oid); o["delivered_at"] = at; self.delivered_count[c] += 1
            rest = o["price"] * 70 // 100
            sec = rest // 2 if o["rid2"] else 0
            cour = min(600 + self.pay[oid], o["price"] - rest)
            self.ledger.append({"order_id": oid, "courier_id": c, "restaurant_id": o["rid"], "second_restaurant_id": o["rid2"], "second_restaurant": sec, "price": o["price"],
                                "restaurant": rest - sec, "courier": cour, "platform": o["price"] - rest - cour})
        self.sched[c] = None
        self.lastrep[c] = snap
        pick = self.rnd.random()
        if pick < self.pundo: self.undo_pending[c] = True
        self.after(at, r, own=c)
        self.check_courier(c, r[1]["courier"])
        if c in self.undo_pending: self.push(t + self.rnd.randrange(0, 80), "undo", c)
        elif pick < self.pundo + self.poff and len(self.offline) < self.n // 2 and c not in self.offline:
            self.go_offline(max(self.latest, t), c)

    def do_undo(self, t, c):
        self.undo_pending.pop(c, None)
        snap = self.lastrep[c]; oid = snap["oid"]
        r = undo(int(c[1:]), oid, t)
        need(r[0] == 200 and set(r[1]) == {"courier", "dispatches", "routes"}, "undo of %s %s at %s (clock %s): %s %s" % (snap["ev"], oid, t, self.latest, r[0], r[1]))
        self.nundo += 1
        x = self.orders[oid]
        self.loc[c] = snap["loc"]; self.board[c] = snap["board"]
        for b, p in snap["pay"].items(): self.pay[b] = p
        if snap["ev"] == "picked_up": x["picked_up_at"] = None
        elif snap["ev"] == "second_picked_up": x["picked2_at"] = None
        else:
            x["delivered_at"] = None; self.delivered_count[c] = snap["dc"]
            self.ledger = [e for e in self.ledger if e["order_id"] != oid]
        self.apply_returns(replay_model()["lastret"], t)
        self.sched[c] = None
        self.after(t, r, own=c)
        self.check_courier(c, r[1]["courier"])

    # ---- model of eta
    def etas(self):
        m = replay_model(); out = {}
        for c, route in m["route"].items():
            if not route: continue
            t = self.leave[c]; pos = self.loc[c]
            for st in route:
                o = self.orders[st["order_id"]]; tgt = self.stop_loc(st)
                arr = max(t + self.rate(t) * dist(pos, tgt), self.latest)
                if st["action"] != "dropoff": t = max(arr, self.ready_of(st, o))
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
            rid2 = self.rnd.choice(OTHER[rid]) if self.rnd.random() < self.ptwo else None
            cdel = self.rnd.randrange(1, 700) if self.rnd.random() < self.pcancel else None
            self.push(t, "order", (rid, drop, self.rnd.randrange(1000, 100001, 13), self.rnd.choice((1, 2)), se, rid2, cdel))
        t = 0
        while t <= self.day + 5000:
            self.push(t, "tick"); t += self.tick_every
        n = 0
        while self.heap:
            t, _, kind, data = heapq.heappop(self.heap)
            if kind == "order": self.place_order(t, *data)
            elif kind == "cancel": self.do_cancel(t, data)
            elif kind == "undo": self.do_undo(t, data)
            elif kind == "tick":
                r = tick(t); need(r[0] == 200, r[1]); self.after(t, r)
                m = replay_model()
                for c in sorted(m["route"]):
                    if not m["route"][c] and not m["held"][c] and c not in self.offline and c not in self.undo_pending and len(self.offline) < self.n // 2 and self.rnd.random() < self.poff / 4:
                        self.go_offline(t, c)
            else: self.do_report(t, data[0], data[1], _, data[2])
            n += 1
            if n % check_every == 0: self.compare()
        self.compare(final=True)
        need(all(not r for r in replay_model()["route"].values()), "every route empty at the end of the day")

    # ---- expected views
    def stat(self, x, t):
        f = lambda v: v if v is not None and v <= t else None
        ca, pa, p2, dl = f(x["cancelled_at"]), f(x["picked_up_at"]), f(x["picked2_at"]), f(x["delivered_at"])
        da = cour = None
        for c, a, b in x["log"]:
            if a <= t and (b is None or t < b): da, cour = a, c
        st = "cancelled" if ca is not None else "delivered" if dl is not None else "picked_up" if pa is not None and (x["rid2"] is None or p2 is not None) else "dispatched" if da is not None else "placed"
        return ca, pa, p2, dl, da, cour, st

    def val(self, x, t):
        if x["cancelled_at"] is not None and x["cancelled_at"] <= t: return 0
        return Sim3.val(self, x, t)

    def exp_summary(self, t):
        s = Sim3.exp_summary(self, t)
        led = [e for e in self.ledger if self.orders[e["order_id"]]["delivered_at"] <= t]
        s["restaurant_total"] = sum(e["restaurant"] + e["second_restaurant"] for e in led)
        s["cancelled"] = sum(1 for x in self.orders.values() if x["placed_at"] <= t and x["cancelled_at"] is not None and x["cancelled_at"] <= t)
        return s

    def exp_order(self, oid, t):
        x = self.orders[oid]
        if x["placed_at"] > t: return None
        ca, pa, p2, dl, da, cour, st = self.stat(x, t)
        return {"order_id": oid, "placed_at": x["placed_at"], "dispatched_at": da, "picked_up_at": pa, "delivered_at": dl, "eta": None, "cancelled_at": ca,
                "second_restaurant_id": x["rid2"], "second_ready_at": x["ready2"], "second_picked_up_at": p2, "courier_id": cour, "status": st}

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
            e = self.exp_order(o["order_id"], 10 ** 9)
            e["eta"] = et.get(o["order_id"])
            need(all(o[k] == v for k, v in e.items()), "order %s: %s differs from model %s" % (o["order_id"], {k: o.get(k) for k in e}, e))
        cn = call("GET", "/orders?status=cancelled&limit=200", token=OPS)
        if len([1 for x in self.orders.values() if x["cancelled_at"] is not None]) <= 200:
            need(cn[0] == 200 and [o["order_id"] for o in cn[1]["orders"]] == [oid for oid, x in self.orders.items() if x["cancelled_at"] is not None], "GET /orders?status=cancelled: %s" % (cn[1],))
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
            need(led == self.ledger, "ledger differs from the model:\n%s\n%s" % ([e for e in led if e not in self.ledger][:2], [e for e in self.ledger if e not in led][:2]))
        cs = call("GET", "/couriers", token=OPS)[1]["couriers"]
        m = replay_model()
        for c in cs:
            cid = c["courier_id"]; sh = self.shifts[int(cid[1:]) - 1]
            need(c["route"] == m["route"][cid] and c["order_ids"] == m["held"][cid] and c["capacity"] == self.caps[int(cid[1:]) - 1], "courier %s record vs replay model" % cid)
            need(c["shift"] == ({"start": sh[0], "end": sh[1]} if sh else None), "courier %s shift %s vs %s" % (cid, c["shift"], sh))
            need((c["location"]["x"], c["location"]["y"]) == self.loc[cid] and c["delivered_count"] == self.delivered_count[cid] and c["offline"] == (cid in self.offline),
                 "courier %s location/count/offline %s vs %s %s %s" % (cid, c, self.loc[cid], self.delivered_count[cid], cid in self.offline))

def run_sim4(seed, caps, **kw):
    s = Sim4(seed, caps, **kw); s.run(); return s

def used(s, **mins):
    for k, mn in mins.items():
        need(getattr(s, k) >= mn, "scenario exercised %s only %d times (needs %d)" % (k, getattr(s, k), mn))

@check("S4sim.cancel-day", "Cancellations: customers cancel placed orders (cancelled_at, value 0, summary cancelled, as_of) and are refused too_late once the order is dispatched; never dispatched, not counted by invariant 4")
def _():
    s = run_sim4(91, [1, 2, 1], norders=90, day=2400, pcancel=0.6, poff=0.0, pundo=0.0, ptwo=0.0)
    used(s, ncancel=8)

@check("S4sim.two-restaurant-day", "Two-restaurant orders: stops pickup/second_pickup/dropoff in either order, promised_by, money with the second restaurant's part, eta, as_of, ledger vs an independent model")
def _():
    s = run_sim4(92, [2, 3, 1, 2], norders=80, day=2400, pcancel=0.0, poff=0.0, pundo=0.0, ptwo=0.7, traffic=TR1)
    used(s, ntwo=15)
    s = run_sim4(93, [1, 2], norders=50, day=2200, pcancel=0.0, poff=0.0, pundo=0.0, ptwo=0.6, sched=0.4, late=0.3)
    used(s, ntwo=8)

@check("S4sim.offline-day", "Couriers going offline (idle, or after a stop): unpicked orders back to placed and re-dispatched, offline never dispatched (replay), invariant 4 without them, route finished")
def _():
    s = run_sim4(94, [2, 3, 2, 2, 1, 3], norders=100, day=2400, pcancel=0.0, poff=0.25, pundo=0.0, ptwo=0.2)
    used(s, noff=2)

@check("S4sim.undo-day", "Undone reports: pickup/second pickup/delivery taken back after a delay: stop first again, location, pay, ledger, delivered_count, orders dispatched since back to placed, eta, as_of (stop never made)")
def _():
    s = run_sim4(95, [1, 2, 3, 2], norders=90, day=2400, pcancel=0.0, poff=0.0, pundo=0.4, ptwo=0.25)
    used(s, nundo=10)
    s = run_sim4(96, [3, 2, 4], norders=100, day=2300, pcancel=0.0, poff=0.0, pundo=0.5, ptwo=0.4, late=0.3, traffic=TR2)
    used(s, nundo=10)

@check("S4sim.everything-day", "Stage 4 day: cancellations + offline + undo + two-restaurant orders + traffic + shifts + scheduled orders + late reports together; every view vs the model")
def _():
    s = run_sim4(97, [2, 3, 1, 4, 2, 1], norders=130, day=2800, traffic=TR1, shifts=[(0, 2000), None, (500, 2600), (900, 10 ** 6), None, (0, 1200)], sched=0.3, late=0.3,
                 spread=25, pcancel=0.25, poff=0.1, pundo=0.2, ptwo=0.3)
    used(s, ncancel=3, nundo=3, ntwo=10)
    s = run_sim4(98, [1, 2, 3], norders=70, day=2400, traffic=TR2, shifts=[(0, 1500), (800, 3000), None], sched=0.4, late=0.4, pcancel=0.2, poff=0.15, pundo=0.25, ptwo=0.3)
