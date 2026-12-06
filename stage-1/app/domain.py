"""Dispatch domain: state, transitions, reads (Builder B).

Every mutation checks all of its refusals first, then mutates the live state and returns
(status, body, delta); `apply_delta(delta)` re-applies exactly that effect (replay, import).
"""
import copy
import os
import sys
import time

from . import money

ORDER_FIELDS = ("order_id", "customer_id", "restaurant_id", "dropoff", "price", "status", "placed_at",
                "ready_at", "promised_by", "courier_id", "dispatched_at", "picked_up_at", "delivered_at")
COURIER_FIELDS = ("courier_id", "token", "status", "location", "order_id", "delivered_count", "dispatched_at")
LEDGER_FIELDS = ("order_id", "courier_id", "restaurant_id", "price", "restaurant", "courier", "platform")
DOC_KEYS = ("restaurants", "couriers", "customers", "ops_token", "orders", "ledger", "queues", "max_at",
            "next_seq")
DECISION_SECONDS = 0.35


class ApiError(Exception):
    def __init__(self, status, code, message):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


def _select():
    """(name, module) of the policy that decides; tests may replace this."""
    from . import policy
    return policy.current(), policy.get()


def _base():
    from .policy import base
    return base


def _pub_order(o):
    out = dict(o)
    out["dropoff"] = dict(o["dropoff"])
    return out


def _pub_courier(c):
    return {"courier_id": c["courier_id"], "status": c["status"], "location": dict(c["location"]),
            "order_id": c["order_id"], "delivered_count": c["delivered_count"]}


class _Txn:
    def __init__(self, state):
        self.orders = set()
        self.couriers = set()
        self.ledger = []
        self.queues_before = {cid: list(q) for cid, q in state.queues.items()}
        self.seq_before = state.next_seq
        self.dispatches = []


class State:
    def __init__(self):
        self.restaurants = {}
        self.couriers = {}
        self.customers = {}
        self.ops_token = None
        self.orders = {}
        self.order_ids = []
        self.order_idx = {}
        self.pending = {}
        self.queues = {}
        self.led = []
        self.ledger_idx = {}
        self.max_at = 0
        self.next_seq = 1
        self.tokens = {}
        self.fallbacks = 0

    # ---------------------------------------------------------------- construction
    @classmethod
    def from_reset(cls, body):
        s = cls()
        for r in body["restaurants"]:
            s.restaurants[r["restaurant_id"]] = {"x": r["location"]["x"], "y": r["location"]["y"],
                                                 "prep_seconds": r["prep_seconds"]}
        for c in body["couriers"]:
            s.couriers[c["courier_id"]] = {
                "courier_id": c["courier_id"], "token": c["token"], "status": "idle",
                "location": dict(c["location"]), "order_id": None, "delivered_count": 0, "dispatched_at": None}
        for c in body["customers"]:
            s.customers[c["customer_id"]] = c["token"]
        s.ops_token = body["ops_token"]
        s._index_tokens()
        return s

    def _index_tokens(self):
        self.tokens = {self.ops_token: ("ops", "ops")}
        for cid, c in self.couriers.items():
            self.tokens[c["token"]] = ("courier", cid)
        for uid, t in self.customers.items():
            self.tokens[t] = ("customer", uid)

    def to_doc(self):
        return {
            "restaurants": copy.deepcopy(self.restaurants),
            "couriers": copy.deepcopy(self.couriers),
            "customers": dict(self.customers),
            "ops_token": self.ops_token,
            "orders": [copy.deepcopy(self.orders[oid]) for oid in self.order_ids],
            "ledger": copy.deepcopy(self.led),
            "queues": {cid: list(q) for cid, q in self.queues.items()},
            "max_at": self.max_at,
            "next_seq": self.next_seq,
        }

    @classmethod
    def from_doc(cls, doc):
        try:
            return cls._from_doc(doc)
        except ValueError:
            raise
        except (KeyError, TypeError, AttributeError, IndexError, RecursionError) as e:
            raise ValueError("bad state document: %r" % (e,))

    @classmethod
    def _from_doc(cls, doc):
        def need(cond, msg="bad state document"):
            if not cond:
                raise ValueError(msg)

        def isint(v, lo=0, hi=None):
            return type(v) is int and v >= lo and (hi is None or v <= hi)

        def exact(d, keys):
            need(isinstance(d, dict) and set(d) == set(keys), "bad keys")

        def sid(v):
            need(isinstance(v, str) and v, "bad id")
            return v

        def loc(v):
            exact(v, ("x", "y"))
            need(isint(v["x"], 0, 399) and isint(v["y"], 0, 399), "bad location")
            return {"x": v["x"], "y": v["y"]}

        exact(doc, DOC_KEYS)
        s = cls()
        need(isinstance(doc["restaurants"], dict))
        for rid, r in doc["restaurants"].items():
            sid(rid)
            exact(r, ("x", "y", "prep_seconds"))
            need(isint(r["x"], 0, 399) and isint(r["y"], 0, 399) and isint(r["prep_seconds"]))
            s.restaurants[rid] = dict(r)
        need(isinstance(doc["customers"], dict))
        for uid, t in doc["customers"].items():
            s.customers[sid(uid)] = sid(t)
        s.ops_token = sid(doc["ops_token"])
        need(isinstance(doc["couriers"], dict))
        for cid, c in doc["couriers"].items():
            exact(c, COURIER_FIELDS)
            need(sid(cid) == c["courier_id"] and c["status"] in ("idle", "to_pickup", "to_dropoff"))
            sid(c["token"])
            need(isint(c["delivered_count"]))
            rec = dict(c)
            rec["location"] = loc(c["location"])
            s.couriers[cid] = rec
        s._index_tokens()
        need(len(s.tokens) == len(s.couriers) + len(s.customers) + 1, "duplicate tokens")
        need(isint(doc["max_at"]) and isint(doc["next_seq"], 1))
        s.max_at, s.next_seq = doc["max_at"], doc["next_seq"]
        need(isinstance(doc["orders"], list))
        prev = None
        for o in doc["orders"]:
            exact(o, ORDER_FIELDS)
            oid = sid(o["order_id"])
            need(oid not in s.orders and o["customer_id"] in s.customers and o["restaurant_id"] in s.restaurants)
            rest = s.restaurants[o["restaurant_id"]]
            drop = loc(o["dropoff"])
            need(isint(o["price"], 1000, 100000) and isint(o["placed_at"], 0, s.max_at))
            need(o["ready_at"] == o["placed_at"] + rest["prep_seconds"])
            need(o["promised_by"] == o["ready_at"] + money.travel(rest, drop) + 900)
            key = (o["placed_at"], oid)
            need(prev is None or key > prev, "orders out of order")
            prev = key
            st = o["status"]
            need(st in ("placed", "dispatched", "picked_up", "delivered"))
            rank = ("placed", "dispatched", "picked_up", "delivered").index(st)
            for rk, f in ((1, "dispatched_at"), (2, "picked_up_at"), (3, "delivered_at")):
                if rank >= rk:
                    need(isint(o[f], 0, s.max_at))
                else:
                    need(o[f] is None)
            if rank >= 1:
                need(o["courier_id"] in s.couriers)
            else:
                need(o["courier_id"] is None)
            rec = dict(o)
            rec["dropoff"] = drop
            s.orders[oid] = rec
            s.order_ids.append(oid)
            s.order_idx[oid] = len(s.order_ids) - 1
            if st == "placed":
                s.pending[oid] = rec
        need(s.next_seq > len(s.orders))
        busy = {}
        for cid, c in s.couriers.items():
            if c["status"] == "idle":
                need(c["order_id"] is None and c["dispatched_at"] is None)
            else:
                o = s.orders.get(c["order_id"])
                need(o is not None and o["courier_id"] == cid and isint(c["dispatched_at"]))
                need(o["status"] == ("dispatched" if c["status"] == "to_pickup" else "picked_up"))
                need(c["dispatched_at"] == o["dispatched_at"])
                busy[o["order_id"]] = cid
        for o in s.orders.values():
            if o["status"] in ("dispatched", "picked_up"):
                need(busy.get(o["order_id"]) == o["courier_id"])
        need(isinstance(doc["ledger"], list))
        for e in doc["ledger"]:
            exact(e, LEDGER_FIELDS)
            o = s.orders.get(e["order_id"])
            need(o is not None and o["status"] == "delivered" and e["order_id"] not in s.ledger_idx)
            need(e["courier_id"] == o["courier_id"] and e["restaurant_id"] == o["restaurant_id"]
                 and e["price"] == o["price"])
            need((e["restaurant"], e["courier"], e["platform"]) ==
                 money.split(o["price"], s.restaurants[o["restaurant_id"]], o["dropoff"]))
            s.ledger_idx[e["order_id"]] = len(s.led)
            s.led.append(dict(e))
        need(len(s.led) == sum(1 for o in s.orders.values() if o["status"] == "delivered"))
        need(isinstance(doc["queues"], dict))
        seen = set()
        for cid, q in doc["queues"].items():
            need(cid in s.couriers and isinstance(q, list) and q)
            for oid in q:
                need(oid in s.pending and oid not in seen)
                seen.add(oid)
            s.queues[cid] = list(q)
        return s

    def apply_delta(self, delta):
        for oid, o in delta["orders"].items():
            if oid not in self.orders:
                self.order_ids.append(oid)
                self.order_idx[oid] = len(self.order_ids) - 1
            rec = _pub_order(o)
            self.orders[oid] = rec
            if rec["status"] == "placed":
                self.pending[oid] = rec
            else:
                self.pending.pop(oid, None)
        for cid, c in delta["couriers"].items():
            rec = dict(c)
            rec["location"] = dict(c["location"])
            self.couriers[cid] = rec
        for e in delta["ledger"]:
            self.ledger_idx[e["order_id"]] = len(self.led)
            self.led.append(dict(e))
        for cid, q in delta["queues"].items():
            if q:
                self.queues[cid] = list(q)
            else:
                self.queues.pop(cid, None)
        self.max_at = delta["max_at"]
        self.next_seq = delta["next_seq"]

    # ---------------------------------------------------------------- lookups
    def caller(self, token):
        return self.tokens.get(token)

    def has_order(self, oid):
        return oid in self.orders

    def has_courier(self, cid):
        return cid in self.couriers

    def has_ledger(self, oid):
        return oid in self.ledger_idx

    has_ledger_entry = has_ledger

    def order_owner(self, oid):
        return self.orders[oid]["customer_id"]

    # ---------------------------------------------------------------- decision plumbing
    def _free(self, c, at):
        st = c["status"]
        if st == "idle":
            return at, c["location"]
        o = self.orders[c["order_id"]]
        r = self.restaurants[o["restaurant_id"]]
        leg = money.travel(r, o["dropoff"])
        if st == "to_pickup":
            pick = max(c["dispatched_at"] + money.travel(c["location"], r), o["ready_at"])
            return max(at, pick + leg), o["dropoff"]
        return max(at, o["picked_up_at"] + leg), o["dropoff"]

    @staticmethod
    def _cand(o):
        return {"order_id": o["order_id"], "restaurant_id": o["restaurant_id"], "dropoff": o["dropoff"],
                "price": o["price"], "placed_at": o["placed_at"], "ready_at": o["ready_at"],
                "promised_by": o["promised_by"]}

    def _view(self, at):
        couriers = {}
        for cid, c in self.couriers.items():
            free_at, free_loc = self._free(c, at)
            couriers[cid] = {"status": c["status"], "location": c["location"], "order_id": c["order_id"],
                             "free_at": free_at, "free_location": free_loc}
        return {"at": at, "restaurants": self.restaurants, "couriers": couriers,
                "pending": {oid: self._cand(o) for oid, o in self.pending.items()},
                "queues": {cid: list(q) for cid, q in self.queues.items()}}

    def _decide(self, at, event):
        """The selected policy's decision, or the starting policy's when it overruns."""
        name, mod = _select()
        if name != "base":
            try:
                if os.environ.get("DISPATCH_FORCE_OVERRUN") == "1":
                    raise TimeoutError("forced overrun")
                deadline = time.monotonic() + DECISION_SECONDS
                dec = mod.decide(self._view(at), event, deadline)
                if time.monotonic() > deadline:
                    raise TimeoutError("late")
                if isinstance(dec, dict):
                    return dec
            except BaseException as e:  # noqa: BLE001 - any policy fault falls back to the base policy
                if isinstance(e, (KeyboardInterrupt, SystemExit)):
                    raise
                if type(e).__name__ != "Overrun" and not isinstance(e, TimeoutError):
                    print("policy %s failed: %r" % (name, e), file=sys.stderr)
            self.fallbacks += 1
        return _base().decide(self._view(at), event, None)

    def _dispatch(self, cid, oid, at, t):
        c, o = self.couriers[cid], self.orders[oid]
        o["status"], o["courier_id"], o["dispatched_at"] = "dispatched", cid, at
        c["status"], c["order_id"], c["dispatched_at"] = "to_pickup", oid, at
        self.pending.pop(oid, None)
        for qc in [qc for qc, q in self.queues.items() if oid in q]:
            q = [x for x in self.queues[qc] if x != oid]
            if q:
                self.queues[qc] = q
            else:
                del self.queues[qc]
        t.orders.add(oid)
        t.couriers.add(cid)
        t.dispatches.append({"courier_id": cid, "order_id": oid})

    def _settle(self, dec, at, t):
        """Apply a decision through the guards; then the overdue guard."""
        used_c, used_o = set(), set()
        new_q, seen = {}, set()
        queues = dec.get("queues")
        for cid, q in (queues.items() if isinstance(queues, dict) else ()):
            if cid not in self.couriers or not isinstance(q, (list, tuple)):
                continue
            clean = []
            for oid in q:
                if isinstance(oid, str) and oid in self.pending and oid not in seen:
                    seen.add(oid)
                    clean.append(oid)
            if clean:
                new_q[cid] = clean
        self.queues = new_q
        ds = dec.get("dispatches")
        for pair in (ds if isinstance(ds, (list, tuple)) else ()):
            try:
                cid, oid = pair
            except (TypeError, ValueError):
                continue
            if (isinstance(cid, str) and isinstance(oid, str) and cid in self.couriers
                    and self.couriers[cid]["status"] == "idle" and oid in self.pending
                    and cid not in used_c and oid not in used_o):
                used_c.add(cid)
                used_o.add(oid)
                self._dispatch(cid, oid, at, t)
        over = [o for o in self.pending.values() if o["promised_by"] <= at]
        if over:
            over.sort(key=lambda o: (o["promised_by"], o["order_id"]))
            idle = [cid for cid, c in self.couriers.items() if c["status"] == "idle"]
            for o in over:
                if not idle:
                    break
                r = self.restaurants[o["restaurant_id"]]
                best = min(idle, key=lambda cid: (money.travel(self.couriers[cid]["location"], r), cid))
                idle.remove(best)
                self._dispatch(best, o["order_id"], at, t)

    def _delta(self, at, t):
        self.max_at = at
        queues = {}
        for cid in set(t.queues_before) | set(self.queues):
            now = self.queues.get(cid, [])
            if now != t.queues_before.get(cid, []):
                queues[cid] = list(now)
        return {"orders": {oid: _pub_order(self.orders[oid]) for oid in sorted(t.orders)},
                "couriers": {cid: {**self.couriers[cid], "location": dict(self.couriers[cid]["location"])}
                             for cid in sorted(t.couriers)},
                "ledger": [dict(e) for e in t.ledger], "max_at": at, "queues": queues,
                "next_seq": self.next_seq}

    def _stale(self, at):
        if at < self.max_at:
            raise ApiError(409, "stale_time", "at %d is lower than the highest accepted at %d" % (at, self.max_at))

    # ---------------------------------------------------------------- mutations
    def place_order(self, customer_id, body):
        at = body["at"]
        self._stale(at)
        rest = self.restaurants[body["restaurant_id"]]
        oid = "ord-%07d" % self.next_seq
        ready = at + rest["prep_seconds"]
        order = {"order_id": oid, "customer_id": customer_id, "restaurant_id": body["restaurant_id"],
                 "dropoff": dict(body["dropoff"]), "price": body["price"], "status": "placed",
                 "placed_at": at, "ready_at": ready,
                 "promised_by": ready + money.travel(rest, body["dropoff"]) + 900,
                 "courier_id": None, "dispatched_at": None, "picked_up_at": None, "delivered_at": None}
        dec = self._decide(at, {"kind": "order", "at": at, "order": self._cand(order)})
        if dec.get("accept") is not True:
            raise ApiError(409, "no_capacity", "the order cannot be delivered")
        t = _Txn(self)
        self.orders[oid] = order
        self.order_ids.append(oid)
        self.order_idx[oid] = len(self.order_ids) - 1
        self.pending[oid] = order
        self.next_seq += 1
        t.orders.add(oid)
        self._settle(dec, at, t)
        delta = self._delta(at, t)
        return 201, {"order": _pub_order(order), "dispatches": t.dispatches}, delta

    def report(self, courier_id, body):
        at = body["at"]
        self._stale(at)
        c = self.couriers[courier_id]
        oid, event = body["order_id"], body["event"]
        if c["order_id"] is None or c["order_id"] != oid:
            raise ApiError(409, "wrong_order", "not this courier's current order")
        o = self.orders[oid]
        if event == "picked_up":
            if c["status"] != "to_pickup":
                raise ApiError(409, "wrong_state", "courier is not on the way to pickup")
            if at < o["ready_at"]:
                raise ApiError(409, "not_ready", "the order is not ready before %d" % o["ready_at"])
        elif c["status"] != "to_dropoff":
            raise ApiError(409, "wrong_state", "courier is not on the way to the drop-off")
        t = _Txn(self)
        t.orders.add(oid)
        t.couriers.add(courier_id)
        if event == "picked_up":
            o["status"], o["picked_up_at"] = "picked_up", at
            c["status"] = "to_dropoff"
            c["location"] = {"x": self.restaurants[o["restaurant_id"]]["x"],
                             "y": self.restaurants[o["restaurant_id"]]["y"]}
        else:
            o["status"], o["delivered_at"] = "delivered", at
            c["status"], c["order_id"], c["dispatched_at"] = "idle", None, None
            c["location"] = dict(o["dropoff"])
            c["delivered_count"] += 1
            r, cour, plat = money.split(o["price"], self.restaurants[o["restaurant_id"]], o["dropoff"])
            entry = {"order_id": oid, "courier_id": courier_id, "restaurant_id": o["restaurant_id"],
                     "price": o["price"], "restaurant": r, "courier": cour, "platform": plat}
            self.ledger_idx[oid] = len(self.led)
            self.led.append(entry)
            t.ledger.append(dict(entry))
        self._settle(self._decide(at, {"kind": "report", "at": at}), at, t)
        delta = self._delta(at, t)
        return 200, {"courier": _pub_courier(c), "dispatches": t.dispatches}, delta

    def tick(self, body):
        at = body["at"]
        self._stale(at)
        t = _Txn(self)
        self._settle(self._decide(at, {"kind": "tick", "at": at}), at, t)
        delta = self._delta(at, t)
        return 200, {"dispatches": t.dispatches}, delta

    # ---------------------------------------------------------------- reads
    def get_order(self, oid):
        if oid not in self.orders:
            raise ApiError(404, "not_found", "unknown order")
        return 200, _pub_order(self.orders[oid])

    def get_courier(self, cid):
        if cid not in self.couriers:
            raise ApiError(404, "not_found", "unknown courier")
        return 200, _pub_courier(self.couriers[cid])

    def _page(self, ids, idx, items, query, keep=None):
        after = query.get("after")
        start = 0
        if after is not None:
            if after not in idx:
                raise ApiError(422, "validation_failed", "after must name a known order")
            start = idx[after] + 1
        out, more = [], False
        for i in range(start, len(ids)):
            item = items(ids[i])
            if keep is not None and not keep(item):
                continue
            if len(out) == query["limit"]:
                more = True
                break
            out.append(item)
        return out, more

    def list_orders(self, query):
        status = query.get("status")
        out, more = self._page(self.order_ids, self.order_idx, self.orders.__getitem__, query,
                               (lambda o: o["status"] == status) if status else None)
        return 200, {"orders": [_pub_order(o) for o in out], "has_more": more}

    def ledger(self, query):
        out, more = self._page(range(len(self.led)), self.ledger_idx, self.led.__getitem__, query)
        return 200, {"entries": [dict(e) for e in out], "has_more": more}

    def summary(self):
        value = 0
        for o in self.orders.values():
            if o["status"] == "delivered":
                value += money.order_value(o["price"], o["delivered_at"] - o["promised_by"])
            elif self.max_at > o["promised_by"] + money.LATE_LIMIT:
                value += money.undelivered_value(o["price"])
        return 200, {"at": self.max_at, "accepted": len(self.orders), "delivered": len(self.led),
                     "value": value, "restaurant_total": sum(e["restaurant"] for e in self.led),
                     "courier_total": sum(e["courier"] for e in self.led),
                     "platform_total": sum(e["platform"] for e in self.led)}
