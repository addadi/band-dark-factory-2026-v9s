"""Dispatch domain: state, routes, transitions, reads (Builder B), stage 4.

Every mutation checks all of its refusals first, then mutates the live state and returns
(status, body, delta); `apply_delta(delta)` re-applies exactly that effect (replay, import).
"""
import copy
import os
import sys
import time

from . import money, traffic

ORDER_FIELDS = ("order_id", "customer_id", "restaurant_id", "dropoff", "price", "status", "placed_at",
                "ready_at", "promised_by", "courier_id", "dispatched_at", "picked_up_at", "delivered_at",
                "scheduled_for", "cancelled_at", "second_restaurant_id", "second_ready_at",
                "second_picked_up_at")
ORDER_DOC_FIELDS = ORDER_FIELDS + ("pay", "dispatch_log")
STATUSES = ("placed", "dispatched", "picked_up", "delivered", "cancelled")
COURIER_FIELDS = ("courier_id", "token", "capacity", "location", "order_ids", "route", "leave_at",
                  "delivered_count", "shift", "last_report_at", "offline", "undo")
UNDO_FIELDS = ("event", "order_id", "location", "pay", "index", "since")
LEDGER_FIELDS = ("order_id", "courier_id", "restaurant_id", "price", "restaurant", "courier", "platform",
                 "second_restaurant_id", "second_restaurant")
DOC_KEYS = ("restaurants", "couriers", "customers", "ops_token", "orders", "ledger", "plans", "max_at",
            "next_seq", "traffic")
DECISION_SECONDS = 0.35
ACTIONS = ("pickup", "second_pickup", "dropoff")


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


def _stop(oid, action):
    return {"order_id": oid, "action": action}


def _pub_order(o, eta=None):
    out = {k: o[k] for k in ORDER_FIELDS}
    out["dropoff"] = dict(o["dropoff"])
    out["eta"] = eta
    return out


def _rec_order(o):
    out = {k: o[k] for k in ORDER_FIELDS}
    out["dropoff"] = dict(o["dropoff"])
    out["pay"] = o["pay"]
    out["dispatch_log"] = [list(x) for x in o["dispatch_log"]]
    return out


def _started(o):
    """One of the order's pickups has been made (it is on board)."""
    return o["picked_up_at"] is not None or o["second_picked_up_at"] is not None


def _all_picked(o):
    return o["picked_up_at"] is not None and (o["second_restaurant_id"] is None
                                              or o["second_picked_up_at"] is not None)


def _rec_courier(c):
    out = dict(c)
    out["location"] = dict(c["location"])
    out["order_ids"] = list(c["order_ids"])
    out["route"] = [dict(s) for s in c["route"]]
    out["shift"] = dict(c["shift"]) if c["shift"] else None
    out["undo"] = copy.deepcopy(c["undo"])
    return out


def _on_shift(c, t):
    sh = c["shift"]
    return sh is None or sh["start"] <= t < sh["end"]


def _status(c):
    if not c["route"]:
        return "idle"
    return "to_dropoff" if c["route"][0]["action"] == "dropoff" else "to_pickup"


def _pub_courier(c):
    return {"courier_id": c["courier_id"], "status": _status(c), "location": dict(c["location"]),
            "order_id": c["route"][0]["order_id"] if c["route"] else None,
            "delivered_count": c["delivered_count"], "capacity": c["capacity"],
            "order_ids": list(c["order_ids"]), "route": [dict(s) for s in c["route"]],
            "shift": dict(c["shift"]) if c["shift"] else None, "offline": c["offline"]}


def _clean_stops(stops, valid_order):
    """A list of well-formed stops on orders `valid_order` accepts, else None."""
    if not isinstance(stops, (list, tuple)):
        return None
    out = []
    for s in stops:
        if (not isinstance(s, dict) or set(s) != {"order_id", "action"} or s["action"] not in ACTIONS
                or not isinstance(s["order_id"], str) or not valid_order(s["order_id"])):
            return None
        out.append(_stop(s["order_id"], s["action"]))
    return out


def _etas(state, courier_ids):
    from . import eta
    return eta.etas(state, courier_ids)


class _Txn:
    def __init__(self, state):
        self.orders = set()
        self.couriers = set()
        self.ledger = []
        self.ledger_removed = []
        self.plans_before = {cid: list(p) for cid, p in state.plans.items()}
        self.dispatches = []
        self.routes = []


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
        self.plans = {}
        self.led = []
        self.ledger_idx = {}
        self.max_at = 0
        self.next_seq = 1
        self.traffic = traffic.default_table()
        self.tokens = {}
        self.fallbacks = 0

    # ---------------------------------------------------------------- construction
    @classmethod
    def from_reset(cls, body):
        s = cls()
        if body.get("traffic"):
            s.traffic = [dict(e) for e in body["traffic"]]
        for r in body["restaurants"]:
            s.restaurants[r["restaurant_id"]] = {"x": r["location"]["x"], "y": r["location"]["y"],
                                                 "prep_seconds": r["prep_seconds"]}
        for c in body["couriers"]:
            s.couriers[c["courier_id"]] = {
                "courier_id": c["courier_id"], "token": c["token"], "capacity": c.get("capacity", 1),
                "location": dict(c["location"]), "order_ids": [], "route": [], "leave_at": None,
                "delivered_count": 0, "shift": dict(c["shift"]) if c.get("shift") else None,
                "last_report_at": None, "offline": False, "undo": None}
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
            "couriers": {cid: _rec_courier(c) for cid, c in self.couriers.items()},
            "customers": dict(self.customers),
            "ops_token": self.ops_token,
            "orders": [_rec_order(self.orders[oid]) for oid in self.order_ids],
            "ledger": copy.deepcopy(self.led),
            "plans": {cid: [dict(s) for s in p] for cid, p in self.plans.items()},
            "max_at": self.max_at,
            "next_seq": self.next_seq,
            "traffic": [dict(e) for e in self.traffic],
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

        def stops(lst):
            need(isinstance(lst, list))
            out = []
            for st in lst:
                exact(st, ("order_id", "action"))
                need(isinstance(st["order_id"], str) and st["action"] in ACTIONS)
                out.append(_stop(st["order_id"], st["action"]))
            return out

        exact(doc, DOC_KEYS)
        s = cls()
        need(isinstance(doc["traffic"], list) and doc["traffic"])
        prev = None
        s.traffic = []
        for e in doc["traffic"]:
            exact(e, ("from", "seconds_per_block"))
            need(isint(e["from"]) and isint(e["seconds_per_block"], traffic.MIN_RATE, traffic.MAX_RATE))
            need((prev is None and e["from"] == 0) or (prev is not None and e["from"] > prev), "traffic order")
            prev = e["from"]
            s.traffic.append(dict(e))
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
            need(sid(cid) == c["courier_id"])
            sid(c["token"])
            need(isint(c["delivered_count"]) and isint(c["capacity"], 1, 4))
            sh = c["shift"]
            if sh is not None:
                exact(sh, ("start", "end"))
                need(isint(sh["start"]) and isint(sh["end"]) and sh["start"] < sh["end"], "bad shift")
                sh = {"start": sh["start"], "end": sh["end"]}
            need(isinstance(c["order_ids"], list) and all(isinstance(o, str) for o in c["order_ids"]))
            rec = dict(c)
            rec["location"] = loc(c["location"])
            rec["order_ids"] = list(c["order_ids"])
            rec["route"] = stops(c["route"])
            rec["shift"] = sh
            need(c["last_report_at"] is None or isint(c["last_report_at"]))
            need(type(c["offline"]) is bool)
            s.couriers[cid] = rec
        s._index_tokens()
        need(len(s.tokens) == len(s.couriers) + len(s.customers) + 1, "duplicate tokens")
        need(isint(doc["max_at"]) and isint(doc["next_seq"], 1))
        s.max_at, s.next_seq = doc["max_at"], doc["next_seq"]
        for c in s.couriers.values():
            need(c["last_report_at"] is None or c["last_report_at"] <= s.max_at)
        need(isinstance(doc["orders"], list))
        prev = None
        for o in doc["orders"]:
            exact(o, ORDER_DOC_FIELDS)
            oid = sid(o["order_id"])
            need(oid not in s.orders and o["customer_id"] in s.customers and o["restaurant_id"] in s.restaurants)
            rest = s.restaurants[o["restaurant_id"]]
            drop = loc(o["dropoff"])
            need(isint(o["price"], 1000, 100000) and isint(o["placed_at"], 0, s.max_at) and isint(o["pay"]))
            sf = o["scheduled_for"]
            if sf is None:
                need(o["ready_at"] == o["placed_at"] + rest["prep_seconds"])
            else:
                need(isint(sf) and sf >= o["placed_at"] + rest["prep_seconds"] and o["ready_at"] == sf)
            sr = o["second_restaurant_id"]
            if sr is None:
                need(o["second_ready_at"] is None and o["second_picked_up_at"] is None)
                promised = o["ready_at"] + traffic.travel(rest, drop, o["ready_at"], s.traffic) + 900
            else:
                need(isinstance(sr, str) and sr in s.restaurants and sr != o["restaurant_id"])
                r2 = s.restaurants[sr]
                need(o["second_ready_at"] == (o["placed_at"] + r2["prep_seconds"] if sf is None else sf))
                rr = max(o["ready_at"], o["second_ready_at"])
                promised = rr + traffic.travel(rest, r2, rr, s.traffic) + traffic.travel(r2, drop, rr, s.traffic) + 900
            need(o["promised_by"] == promised)
            key = (o["placed_at"], oid)
            need(prev is None or key > prev, "orders out of order")
            prev = key
            st = o["status"]
            need(st in STATUSES)
            if st == "cancelled":
                need(isint(o["cancelled_at"], o["placed_at"], s.max_at))
            else:
                need(o["cancelled_at"] is None)
            pk, sp = o["picked_up_at"], o["second_picked_up_at"]
            if st in ("placed", "cancelled"):
                need(o["courier_id"] is None and o["dispatched_at"] is None and pk is None and sp is None
                     and o["delivered_at"] is None)
            else:
                need(o["courier_id"] in s.couriers and isint(o["dispatched_at"], 0, s.max_at))
                need((pk is None or isint(pk, 0, s.max_at)) and (sp is None or isint(sp, 0, s.max_at)))
                allp = pk is not None and (sr is None or sp is not None)
                if st == "dispatched":
                    need(not allp and o["delivered_at"] is None)
                elif st == "picked_up":
                    need(allp and o["delivered_at"] is None)
                else:
                    need(allp and isint(o["delivered_at"], 0, s.max_at))
            log = o["dispatch_log"]
            need(isinstance(log, list))
            for i, ent in enumerate(log):
                need(isinstance(ent, list) and len(ent) == 3 and ent[0] in s.couriers and isint(ent[1], 0, s.max_at)
                     and (ent[2] is None or isint(ent[2], ent[1], s.max_at)))
                need(ent[2] is not None or i == len(log) - 1, "only the last dispatch can be open")
            if st in ("placed", "cancelled"):
                need(not log or log[-1][2] is not None)
            else:
                need(log and log[-1][2] is None and log[-1][0] == o["courier_id"] and log[-1][1] == o["dispatched_at"])
            rec = dict(o)
            rec["dropoff"] = drop
            rec["dispatch_log"] = [list(x) for x in log]
            s.orders[oid] = rec
            s.order_ids.append(oid)
            s.order_idx[oid] = len(s.order_ids) - 1
            if st == "placed":
                s.pending[oid] = rec
        need(s.next_seq > len(s.orders))
        held = {}
        for cid, c in s.couriers.items():
            need(len(set(c["order_ids"])) == len(c["order_ids"]) <= c["capacity"])
            for oid in c["order_ids"]:
                o = s.orders.get(oid)
                need(o is not None and o["courier_id"] == cid and o["status"] in ("dispatched", "picked_up"))
                need(oid not in held)
                held[oid] = cid
            expect = s._stops_needed(c)
            got = [(st["order_id"], st["action"]) for st in c["route"]]
            need(sorted(got) == sorted(expect), "route does not match held orders")
            pos = {st: i for i, st in enumerate(got)}
            for oid in c["order_ids"]:
                for act in ("pickup", "second_pickup"):
                    if (oid, act) in pos:
                        need(pos[(oid, act)] < pos[(oid, "dropoff")])
            if c["route"]:
                need(isint(c["leave_at"], 0, s.max_at))
            else:
                need(c["leave_at"] is None)
        for o in s.orders.values():
            if o["status"] in ("dispatched", "picked_up"):
                need(held.get(o["order_id"]) == o["courier_id"])
        for cid, c in s.couriers.items():
            u = c["undo"]
            if u is None:
                continue
            exact(u, UNDO_FIELDS)
            need(u["event"] in ("picked_up", "second_picked_up", "delivered") and isinstance(u["order_id"], str))
            o = s.orders.get(u["order_id"])
            need(o is not None and o["courier_id"] == cid)
            ev = u["event"]
            if ev == "delivered":
                need(o["status"] == "delivered" and isint(u["index"], 0, len(c["order_ids"])))
            else:
                need(u["index"] is None and o["picked_up_at" if ev == "picked_up" else "second_picked_up_at"]
                     is not None)
            need(isinstance(u["pay"], dict) and all(k in s.orders and isint(v) for k, v in u["pay"].items()))
            need(isinstance(u["since"], list) and len(set(u["since"])) == len(u["since"])
                 and all(x in c["order_ids"] and not _started(s.orders[x]) for x in u["since"]))
            c["undo"] = {"event": ev, "order_id": u["order_id"], "location": loc(u["location"]),
                         "pay": dict(u["pay"]), "index": u["index"], "since": list(u["since"])}
        need(isinstance(doc["ledger"], list))
        for e in doc["ledger"]:
            exact(e, LEDGER_FIELDS)
            o = s.orders.get(e["order_id"])
            need(o is not None and o["status"] == "delivered" and e["order_id"] not in s.ledger_idx)
            need(e["courier_id"] == o["courier_id"] and e["restaurant_id"] == o["restaurant_id"]
                 and e["price"] == o["price"])
            for f in ("restaurant", "courier", "platform", "second_restaurant"):
                need(isint(e[f]))
            total = o["price"] * 70 // 100
            two = o["second_restaurant_id"] is not None
            need(e["second_restaurant_id"] == o["second_restaurant_id"])
            need(e["second_restaurant"] == (total // 2 if two else 0) and e["restaurant"] + e["second_restaurant"]
                 == total and total + e["courier"] + e["platform"] == o["price"])
            s.ledger_idx[e["order_id"]] = len(s.led)
            s.led.append(dict(e))
        need(len(s.led) == sum(1 for o in s.orders.values() if o["status"] == "delivered"))
        need(isinstance(doc["plans"], dict))
        for cid, p in doc["plans"].items():
            need(cid in s.couriers)
            plan = stops(p)
            need(plan)
            s.plans[cid] = plan
        return s

    def _stops_needed(self, c):
        """[(order_id, action)] a courier's route must hold: the remaining stops of its held orders."""
        need = []
        for oid in c["order_ids"]:
            o = self.orders[oid]
            if o["picked_up_at"] is None:
                need.append((oid, "pickup"))
            if o["second_restaurant_id"] is not None and o["second_picked_up_at"] is None:
                need.append((oid, "second_pickup"))
            need.append((oid, "dropoff"))
        return need

    def _resort_pending(self):
        """`pending` is kept in order-list order (so a replayed state decides like the live one)."""
        self.pending = dict(sorted(self.pending.items(), key=lambda kv: self.order_idx[kv[0]]))

    def _ledger_drop(self, oids):
        gone = set(oids)
        self.led = [e for e in self.led if e["order_id"] not in gone]
        self.ledger_idx = {e["order_id"]: i for i, e in enumerate(self.led)}

    def apply_delta(self, delta):
        resort = False
        for oid, o in delta["orders"].items():
            if oid not in self.orders:
                self.order_ids.append(oid)
                self.order_idx[oid] = len(self.order_ids) - 1
            rec = _rec_order(o)
            self.orders[oid] = rec
            if rec["status"] == "placed":
                if oid not in self.pending:
                    resort = resort or (self.order_idx[oid] != len(self.order_ids) - 1)
                self.pending[oid] = rec
            else:
                self.pending.pop(oid, None)
        if resort:
            self._resort_pending()
        for cid, c in delta["couriers"].items():
            self.couriers[cid] = _rec_courier(c)
        if delta.get("ledger_remove"):
            self._ledger_drop(delta["ledger_remove"])
        for e in delta["ledger"]:
            self.ledger_idx[e["order_id"]] = len(self.led)
            self.led.append(dict(e))
        for cid, p in delta["plans"].items():
            if p:
                self.plans[cid] = [dict(s) for s in p]
            else:
                self.plans.pop(cid, None)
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
    @staticmethod
    def _cand(o):
        return {"order_id": o["order_id"], "restaurant_id": o["restaurant_id"], "dropoff": o["dropoff"],
                "price": o["price"], "placed_at": o["placed_at"], "ready_at": o["ready_at"],
                "promised_by": o["promised_by"], "scheduled_for": o["scheduled_for"],
                "second_restaurant_id": o["second_restaurant_id"], "second_ready_at": o["second_ready_at"]}

    def _view(self, at, event):
        # a courier may reorder all its stops in the response to its own stop report or offline report;
        # after an undo it is on its way to the stop taken back
        own = event["courier_id"] if event["kind"] in ("report", "second_picked_up", "offline") else None
        couriers, orders = {}, {}
        for cid, c in self.couriers.items():
            couriers[cid] = {"capacity": c["capacity"], "location": c["location"], "leave_at": c["leave_at"],
                             "route": list(c["route"]), "order_ids": list(c["order_ids"]),
                             "on_its_way": bool(c["route"]) and cid != own,
                             "shift": dict(c["shift"]) if c["shift"] else None,
                             "last_report_at": c["last_report_at"], "offline": c["offline"]}
            for oid in c["order_ids"]:
                o = self.orders[oid]
                d = self._cand(o)
                d["picked_up"] = o["picked_up_at"] is not None
                d["second_picked_up"] = o["second_picked_up_at"] is not None
                d["on_board"] = _started(o)
                orders[oid] = d
        for oid, o in self.pending.items():
            d = self._cand(o)
            d["picked_up"] = d["second_picked_up"] = d["on_board"] = False
            orders[oid] = d
        return {"at": at, "max_at": at, "traffic": self.traffic, "restaurants": self.restaurants,
                "couriers": couriers, "orders": orders, "pending": list(self.pending),
                "plans": {cid: list(p) for cid, p in self.plans.items()}}

    def _last_resort(self, view, event):
        """Domain-internal decision: used only when the selected policy and base both fail."""
        orders = dict(view["orders"])
        pend = list(view["pending"])
        if event["kind"] == "order":
            cand = dict(event["order"])
            cand["picked_up"] = cand["second_picked_up"] = cand["on_board"] = False
            orders[cand["order_id"]] = cand
            pend.append(cand["order_id"])
        room = {cid: c["capacity"] - len(c["order_ids"]) for cid, c in view["couriers"].items()}
        dispatches = []
        for oid in pend:
            r = view["restaurants"][orders[oid]["restaurant_id"]]
            best = min((cid for cid in room if room[cid] > 0 and _on_shift(view["couriers"][cid], view["at"])
                        and not view["couriers"][cid].get("offline")),
                       key=lambda cid: (traffic.travel(view["couriers"][cid]["location"], r, view["at"],
                                                       view["traffic"]), cid), default=None)
            if best is None:
                continue
            room[best] -= 1
            dispatches.append([best, oid])
        dec = {"plans": {}, "dispatches": dispatches, "routes": {}}
        if event["kind"] == "order":
            dec["accept"] = any(d[1] == event["order"]["order_id"] for d in dispatches)
        return dec

    def _decide(self, at, event):
        """The selected policy's decision; base's when it overruns; a last resort if both fail."""
        name, mod = _select()
        if name != "base":
            try:
                if os.environ.get("DISPATCH_FORCE_OVERRUN") == "1":
                    raise TimeoutError("forced overrun")
                deadline = time.monotonic() + DECISION_SECONDS
                dec = mod.decide(self._view(at, event), event, deadline)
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
        try:
            dec = _base().decide(self._view(at, event), event, None)
            if isinstance(dec, dict):
                return dec
        except Exception as e:  # noqa: BLE001
            print("base policy failed: %r" % (e,), file=sys.stderr)
        self.fallbacks += 1
        return self._last_resort(self._view(at, event), event)

    def _dispatch(self, cid, oid, at, t):
        c, o = self.couriers[cid], self.orders[oid]
        o["status"], o["courier_id"], o["dispatched_at"] = "dispatched", cid, at
        if not c["route"]:
            c["leave_at"] = at
        o["dispatch_log"].append([cid, at, None])
        c["order_ids"].append(oid)
        c["route"].append(_stop(oid, "pickup"))
        if o["second_restaurant_id"] is not None:
            c["route"].append(_stop(oid, "second_pickup"))
        c["route"].append(_stop(oid, "dropoff"))
        if c["undo"] is not None:
            c["undo"]["since"].append(oid)  # an undo of the courier's last report sends this order back
        self.pending.pop(oid, None)
        t.orders.add(oid)
        t.couriers.add(cid)
        t.dispatches.append({"courier_id": cid, "order_id": oid})

    def _route_ok(self, c, stops, on_way):
        need = self._stops_needed(c)
        got = [(s["order_id"], s["action"]) for s in stops]
        if sorted(got) != sorted(need):
            return False
        pos = {g: i for i, g in enumerate(got)}
        for oid in c["order_ids"]:
            for act in ("pickup", "second_pickup"):
                if (oid, act) in pos and pos[(oid, act)] > pos[(oid, "dropoff")]:
                    return False
        if on_way and (not stops or stops[0] != c["route"][0]):
            return False
        return True

    def _settle(self, dec, at, own, t):
        """Apply a decision through the guards (dispatch, route, overdue); then store the plans."""
        moving = {cid for cid, c in self.couriers.items() if c["route"] and cid != own}
        used_o = set()
        ds = dec.get("dispatches")
        for pair in (ds if isinstance(ds, (list, tuple)) else ()):
            try:
                cid, oid = pair
            except (TypeError, ValueError):
                continue
            if (isinstance(cid, str) and isinstance(oid, str) and cid in self.couriers
                    and len(self.couriers[cid]["order_ids"]) < self.couriers[cid]["capacity"]
                    and _on_shift(self.couriers[cid], at) and not self.couriers[cid]["offline"]
                    and oid in self.pending and oid not in used_o):
                used_o.add(oid)
                self._dispatch(cid, oid, at, t)
        routes = dec.get("routes")
        if isinstance(routes, dict):
            for cid in sorted(k for k in routes if isinstance(k, str)):
                c = self.couriers.get(cid)
                if c is None:
                    continue
                stops = _clean_stops(routes[cid], lambda oid, c=c: oid in c["order_ids"])
                if stops is not None and self._route_ok(c, stops, cid in moving):
                    c["route"] = stops
                    t.couriers.add(cid)
                    t.routes.append({"courier_id": cid, "stops": [dict(s) for s in stops]})
        over = [o for o in self.pending.values() if o["promised_by"] <= at]
        if over:
            over.sort(key=lambda o: (o["promised_by"], o["order_id"]))
            idle = sorted(cid for cid, c in self.couriers.items()
                          if not c["route"] and _on_shift(c, at) and not c["offline"])
            for o in over:
                if not idle:
                    break
                self._dispatch(idle.pop(0), o["order_id"], at, t)  # the lowest courier_id
        plans = dec.get("plans")
        new = {}
        for cid, p in (plans.items() if isinstance(plans, dict) else ()):
            c = self.couriers.get(cid) if isinstance(cid, str) else None
            if c is None:
                continue
            clean = _clean_stops(p, lambda oid: True)  # shape only; a malformed plan is dropped whole
            if clean is None:
                continue
            # keep the valid stops: drop only those whose order is neither pending nor held by this courier
            clean = [x for x in clean if x["order_id"] in c["order_ids"]
                     or (x["order_id"] in self.pending and not c["offline"])]
            if clean:
                new[cid] = clean
        self.plans = new

    def _delta(self, at, t):
        at = self.max_at = max(self.max_at, at)
        plans = {}
        for cid in set(t.plans_before) | set(self.plans):
            now = self.plans.get(cid, [])
            if now != t.plans_before.get(cid, []):
                plans[cid] = [dict(s) for s in now]
        return {"orders": {oid: _rec_order(self.orders[oid]) for oid in sorted(t.orders)},
                "couriers": {cid: _rec_courier(self.couriers[cid]) for cid in sorted(t.couriers)},
                "ledger": [dict(e) for e in t.ledger], "ledger_remove": list(t.ledger_removed),
                "plans": plans, "max_at": at, "next_seq": self.next_seq}

    def _stale(self, at):
        if at < self.max_at:
            raise ApiError(409, "stale_time", "at %d is lower than the highest accepted at %d" % (at, self.max_at))

    def _routes_out(self, t):
        return sorted(t.routes, key=lambda r: r["courier_id"])

    # ---------------------------------------------------------------- mutations
    def place_order(self, customer_id, body):
        at = body["at"]
        self._stale(at)
        rest = self.restaurants[body["restaurant_id"]]
        oid = "ord-%07d" % self.next_seq
        sched = body.get("scheduled_for")
        sec = body.get("second_restaurant_id")
        ready = at + rest["prep_seconds"] if sched is None else sched
        if sec is None:
            sready = None
            promised = ready + traffic.travel(rest, body["dropoff"], ready, self.traffic) + 900
        else:
            r2 = self.restaurants[sec]
            sready = at + r2["prep_seconds"] if sched is None else sched
            rr = max(ready, sready)
            promised = (rr + traffic.travel(rest, r2, rr, self.traffic)
                        + traffic.travel(r2, body["dropoff"], rr, self.traffic) + 900)
        order = {"order_id": oid, "customer_id": customer_id, "restaurant_id": body["restaurant_id"],
                 "dropoff": dict(body["dropoff"]), "price": body["price"], "status": "placed",
                 "placed_at": at, "ready_at": ready, "promised_by": promised,
                 "courier_id": None, "dispatched_at": None, "picked_up_at": None, "delivered_at": None,
                 "scheduled_for": sched, "cancelled_at": None, "second_restaurant_id": sec,
                 "second_ready_at": sready, "second_picked_up_at": None, "pay": 0, "dispatch_log": []}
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
        self._settle(dec, at, None, t)
        delta = self._delta(at, t)
        return 201, {"order": self._render(order), "dispatches": t.dispatches,
                     "routes": self._routes_out(t)}, delta

    def cancel_order(self, oid, body):
        at = body["at"]
        self._stale(at)
        o = self.orders[oid]
        if o["status"] != "placed":
            raise ApiError(409, "too_late", "only a placed order can be cancelled")
        t = _Txn(self)
        o["status"], o["cancelled_at"] = "cancelled", at
        self.pending.pop(oid, None)
        t.orders.add(oid)
        self._settle(self._decide(at, {"kind": "cancel", "at": at, "order_id": oid}), at, None, t)
        delta = self._delta(at, t)
        return 200, {"order": self._render(o), "dispatches": t.dispatches,
                     "routes": self._routes_out(t)}, delta

    def report(self, courier_id, body):
        event = body["event"]
        if event == "offline":
            return self._offline(courier_id, body)
        if event == "undo":
            return self._undo(courier_id, body)
        return self._stop_report(courier_id, body)

    def _revert(self, oids, c, at, t):
        """Orders `oids` held by courier `c` (no pickup made) go back to `placed`; their stops leave its route."""
        gone = set(oids)
        for oid in oids:
            o = self.orders[oid]
            o["status"], o["courier_id"], o["dispatched_at"] = "placed", None, None
            o["dispatch_log"][-1][2] = at
            self.pending[oid] = o
            t.orders.add(oid)
        c["order_ids"] = [x for x in c["order_ids"] if x not in gone]
        c["route"] = [s for s in c["route"] if s["order_id"] not in gone]
        if gone:
            self._resort_pending()
        t.couriers.add(c["courier_id"])
        return list(oids)

    def _offline(self, courier_id, body):
        at = body["at"]
        self._stale(at)
        c = self.couriers[courier_id]
        if c["offline"]:
            raise ApiError(409, "wrong_state", "the courier is already offline")
        t = _Txn(self)
        returned = self._revert([x for x in c["order_ids"] if not _started(self.orders[x])], c, at, t)
        c["offline"], c["undo"], c["last_report_at"] = True, None, at
        c["leave_at"] = at if c["route"] else None  # it has not left yet
        dec = self._decide(at, {"kind": "offline", "at": at, "courier_id": courier_id, "returned": returned})
        self._settle(dec, at, courier_id, t)
        delta = self._delta(at, t)
        return 200, {"courier": _pub_courier(c), "dispatches": t.dispatches,
                     "routes": self._routes_out(t)}, delta

    def _undo(self, courier_id, body):
        at = body["at"]
        self._stale(at)
        c = self.couriers[courier_id]
        u = c["undo"]
        if u is None:
            raise ApiError(409, "wrong_state", "the courier's last report is not a stop report")
        if body["order_id"] != u["order_id"]:
            raise ApiError(409, "wrong_order", "that is not the order of the courier's last report")
        t = _Txn(self)
        oid, event = u["order_id"], u["event"]
        o = self.orders[oid]
        returned = self._revert([x for x in u["since"] if x in c["order_ids"]], c, at, t)
        for x, share in u["pay"].items():
            self.orders[x]["pay"] -= share
            t.orders.add(x)
        t.orders.add(oid)
        if event == "picked_up":
            o["picked_up_at"] = None
        elif event == "second_picked_up":
            o["second_picked_up_at"] = None
        else:
            o["delivered_at"] = None
            t.ledger_removed.append(oid)
            self._ledger_drop([oid])
            c["delivered_count"] -= 1
            c["order_ids"].insert(u["index"], oid)
        o["status"] = "picked_up" if _all_picked(o) else "dispatched"
        c["route"].insert(0, _stop(oid, {"picked_up": "pickup", "second_picked_up": "second_pickup",
                                         "delivered": "dropoff"}[event]))
        c["location"] = dict(u["location"])
        c["undo"], c["last_report_at"], c["leave_at"] = None, at, at  # it sets out for the stop again
        dec = self._decide(at, {"kind": "undo", "at": at, "courier_id": courier_id, "order_id": oid,
                                "returned": returned})
        self._settle(dec, at, None, t)  # on its way: the route keeps its first stop
        delta = self._delta(at, t)
        return 200, {"courier": _pub_courier(c), "dispatches": t.dispatches,
                     "routes": self._routes_out(t)}, delta

    def _stop_report(self, courier_id, body):
        at = body["at"]
        c = self.couriers[courier_id]
        oid, event = body["order_id"], body["event"]
        # a late report is stale only against the courier's own previous report and the order's dispatch
        last = c["last_report_at"]
        if last is not None and at < last:
            raise ApiError(409, "stale_time", "at %d is lower than the courier's previous report at %d" % (at, last))
        known = self.orders.get(oid) if isinstance(oid, str) else None  # any known dispatched order, held or not
        if event in ("picked_up", "second_picked_up") and known is not None and known["dispatched_at"] is not None \
                and at < known["dispatched_at"]:
            raise ApiError(409, "stale_time", "at %d is lower than dispatched_at %d" % (at, known["dispatched_at"]))
        if oid not in c["order_ids"]:
            raise ApiError(409, "wrong_order", "the courier does not hold this order")
        o = self.orders[oid]
        want = {"picked_up": "pickup", "second_picked_up": "second_pickup", "delivered": "dropoff"}[event]
        if not c["route"] or c["route"][0] != _stop(oid, want):
            raise ApiError(409, "wrong_state", "not the first stop of the courier's route")
        if event == "picked_up" and at < o["ready_at"]:
            raise ApiError(409, "not_ready", "the order is not ready before %d" % o["ready_at"])
        if event == "second_picked_up" and at < o["second_ready_at"]:
            raise ApiError(409, "not_ready", "the second pickup is not ready before %d" % o["second_ready_at"])
        t = _Txn(self)
        t.orders.add(oid)
        t.couriers.add(courier_id)
        if event == "picked_up":
            r = self.restaurants[o["restaurant_id"]]
            here = {"x": r["x"], "y": r["y"]}
        elif event == "second_picked_up":
            r = self.restaurants[o["second_restaurant_id"]]
            here = {"x": r["x"], "y": r["y"]}
        else:
            here = dict(o["dropoff"])
        undo = {"event": event, "order_id": oid, "location": dict(c["location"]), "pay": {},
                "index": c["order_ids"].index(oid) if event == "delivered" else None, "since": []}
        # shared travel: the leg location -> this stop is paid by the orders on board when it left
        aboard = [x for x in c["order_ids"] if _started(self.orders[x])]
        if aboard:
            share = money.leg_share(money.blocks(c["location"], here), len(aboard))
            for x in aboard:
                self.orders[x]["pay"] += share
                undo["pay"][x] = share
                t.orders.add(x)
        c["route"].pop(0)
        c["location"] = here
        if event == "picked_up":
            o["picked_up_at"] = at
        elif event == "second_picked_up":
            o["second_picked_up_at"] = at
        if event != "delivered":
            if _all_picked(o):
                o["status"] = "picked_up"
        else:
            o["status"], o["delivered_at"] = "delivered", at
            c["order_ids"].remove(oid)
            c["delivered_count"] += 1
            rest1, rest2, cour, plat = money.split4(o["price"], o["pay"], o["second_restaurant_id"] is not None)
            entry = {"order_id": oid, "courier_id": courier_id, "restaurant_id": o["restaurant_id"],
                     "price": o["price"], "restaurant": rest1, "courier": cour, "platform": plat,
                     "second_restaurant_id": o["second_restaurant_id"], "second_restaurant": rest2}
            self.ledger_idx[oid] = len(self.led)
            self.led.append(entry)
            t.ledger.append(dict(entry))
        c["undo"] = undo
        c["last_report_at"] = at
        now = max(self.max_at, at)  # decisions are made at the highest accepted `at`
        c["leave_at"] = now if c["route"] else None
        ev = {"kind": "report", "at": at, "courier_id": courier_id}
        if event == "second_picked_up":
            ev = {"kind": "second_picked_up", "at": at, "courier_id": courier_id, "order_id": oid}
        dec = self._decide(now, ev)
        self._settle(dec, now, courier_id, t)
        delta = self._delta(now, t)
        return 200, {"courier": _pub_courier(c), "dispatches": t.dispatches,
                     "routes": self._routes_out(t)}, delta

    def tick(self, body):
        at = body["at"]
        self._stale(at)
        t = _Txn(self)
        self._settle(self._decide(at, {"kind": "tick", "at": at}), at, None, t)
        delta = self._delta(at, t)
        return 200, {"dispatches": t.dispatches, "routes": self._routes_out(t)}, delta

    # ---------------------------------------------------------------- reads
    def _render(self, o):
        return self._render_many([o])[0]

    def _render_many(self, orders):
        """Public order objects; `eta` for the dispatched / picked_up ones (one estimate per courier)."""
        cids = sorted({o["courier_id"] for o in orders if o["status"] in ("dispatched", "picked_up")})
        etas = _etas(self, cids) if cids else {}
        return [_pub_order(o, etas.get(o["order_id"])) for o in orders]

    def get_order(self, oid):
        if oid not in self.orders:
            raise ApiError(404, "not_found", "unknown order")
        return 200, self._render(self.orders[oid])

    def get_courier(self, cid):
        if cid not in self.couriers:
            raise ApiError(404, "not_found", "unknown courier")
        return 200, _pub_courier(self.couriers[cid])

    def list_couriers(self):
        return 200, {"couriers": [_pub_courier(self.couriers[cid]) for cid in sorted(self.couriers)]}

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
        return 200, {"orders": self._render_many(out), "has_more": more}

    def ledger(self, query):
        out, more = self._page(range(len(self.led)), self.ledger_idx, self.led.__getitem__, query)
        return 200, {"entries": [dict(e) for e in out], "has_more": more}

    def summary(self):
        value = cancelled = 0
        for o in self.orders.values():
            if o["status"] == "cancelled":
                cancelled += 1  # value 0, even if it had been counted as lost
            elif o["status"] == "delivered":
                value += money.order_value(o["price"], o["delivered_at"] - o["promised_by"])
            elif self.max_at > o["promised_by"] + money.LATE_LIMIT:
                value += money.undelivered_value(o["price"])
        return 200, {"at": self.max_at, "accepted": len(self.orders), "cancelled": cancelled,
                     "delivered": len(self.led), "value": value,
                     "restaurant_total": sum(e["restaurant"] + e["second_restaurant"] for e in self.led),
                     "courier_total": sum(e["courier"] for e in self.led),
                     "platform_total": sum(e["platform"] for e in self.led)}
