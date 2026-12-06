import copy
import heapq
import os
import random
import types
import unittest
from unittest import mock

from app import domain, money, validate
from app.domain import ApiError, State
from app.policy import Overrun, base


def reset_body(couriers=3, restaurants=2):
    rs = [{"restaurant_id": "r%d" % i, "location": {"x": 10 + 40 * (i - 1), "y": 12 + 30 * (i - 1)}, "prep_seconds": 600}
          for i in range(1, restaurants + 1)]
    cs = [{"courier_id": "c%d" % i, "location": {"x": 3 * i, "y": 40}, "token": "tc%d" % i}
          for i in range(1, couriers + 1)]
    us = [{"customer_id": "u%d" % i, "token": "tu%d" % i} for i in (1, 2)]
    return validate.reset({"restaurants": rs, "couriers": cs, "customers": us, "ops_token": "ops"})


def order_body(at, rid="r1", price=8400, drop=(30, 18)):
    return validate.order({"restaurant_id": rid, "dropoff": {"x": drop[0], "y": drop[1]}, "price": price,
                           "at": at}, {"r1": 1, "r2": 1})


def rep(event, oid, at):
    return validate.report({"event": event, "order_id": oid, "at": at})


def err(fn, *a):
    try:
        fn(*a)
    except ApiError as e:
        return e.status, e.code
    raise AssertionError("no error")


def fake_policy(decide, name="optx"):
    mod = types.SimpleNamespace(decide=decide)
    return mock.patch.object(domain, "_select", lambda: (name, mod))


def accept_all(view, event, deadline):
    """Accepts every order, queues nothing, dispatches the oldest pending order to each idle courier."""
    pend = dict(view["pending"])
    if event["kind"] == "order":
        pend[event["order"]["order_id"]] = event["order"]
    ds = []
    oids = sorted(pend)
    for cid in sorted(view["couriers"]):
        if view["couriers"][cid]["status"] == "idle" and oids:
            ds.append([cid, oids.pop(0)])
    return {"accept": True, "queues": {}, "dispatches": ds}


class Basics(unittest.TestCase):
    def test_reset_state(self):
        s = State.from_reset(reset_body())
        self.assertEqual(s.max_at, 0)
        self.assertEqual(s.caller("tc2"), ("courier", "c2"))
        self.assertEqual(s.caller("tu1"), ("customer", "u1"))
        self.assertEqual(s.caller("ops"), ("ops", "ops"))
        self.assertIsNone(s.caller("nope"))
        self.assertEqual(s.get_courier("c1")[1], {"courier_id": "c1", "status": "idle", "location": {"x": 3, "y": 40},
                                                  "order_id": None, "delivered_count": 0})
        self.assertEqual(err(s.get_courier, "zz"), (404, "not_found"))
        self.assertEqual(err(s.get_order, "zz"), (404, "not_found"))

    def test_place_dispatches_to_idle(self):
        s = State.from_reset(reset_body())
        st, body, delta = s.place_order("u1", order_body(3605))
        self.assertEqual(st, 201)
        o = body["order"]
        rest = {"x": 10, "y": 12}
        self.assertEqual(o["ready_at"], 3605 + 600)
        self.assertEqual(o["promised_by"], 3605 + 600 + money.travel(rest, {"x": 30, "y": 18}) + 900)
        self.assertEqual(o["customer_id"], "u1")
        self.assertEqual(o["status"], "dispatched")
        self.assertEqual(o["dispatched_at"], 3605)
        self.assertEqual(body["dispatches"], [{"courier_id": o["courier_id"], "order_id": o["order_id"]}])
        c = s.get_courier(o["courier_id"])[1]
        self.assertEqual((c["status"], c["order_id"]), ("to_pickup", o["order_id"]))
        self.assertEqual(s.max_at, 3605)
        self.assertEqual(s.order_owner(o["order_id"]), "u1")
        self.assertEqual(set(delta), {"orders", "couriers", "ledger", "max_at", "queues", "next_seq"})

    def test_ids_sort_with_insertion(self):
        s = State.from_reset(reset_body(couriers=1))
        ids = []
        with fake_policy(accept_all):
            for i in range(25):
                st, b, _ = s.place_order("u1", order_body(i, price=1000))
                ids.append(b["order"]["order_id"])
        self.assertEqual(ids, sorted(ids))
        self.assertEqual(len(set(ids)), 25)


class StaleAndRefusal(unittest.TestCase):
    def test_stale_all_mutations(self):
        s = State.from_reset(reset_body())
        s.tick({"at": 100})
        self.assertEqual(err(s.place_order, "u1", order_body(99)), (409, "stale_time"))
        self.assertEqual(err(s.report, "c1", rep("picked_up", "x", 99)), (409, "stale_time"))
        self.assertEqual(err(s.tick, {"at": 99}), (409, "stale_time"))
        s.tick({"at": 100})  # equal is fine
        self.assertEqual(s.max_at, 100)

    def test_stale_before_state_checks(self):
        s = State.from_reset(reset_body())
        s.tick({"at": 100})
        self.assertEqual(err(s.report, "c1", rep("delivered", "nope", 5)), (409, "stale_time"))

    def test_no_capacity_changes_nothing(self):
        s = State.from_reset(reset_body())
        before = copy.deepcopy(s.to_doc())
        with fake_policy(lambda v, e, d: {"accept": False, "queues": {}, "dispatches": []}):
            self.assertEqual(err(s.place_order, "u1", order_body(500)), (409, "no_capacity"))
        self.assertEqual(s.to_doc(), before)
        self.assertEqual(s.max_at, 0)
        st, b, _ = s.place_order("u1", order_body(1))
        self.assertEqual(b["order"]["order_id"], "ord-0000001")  # no id was used by the refusal


def to_state(s, status, ev_order_at=1000):
    """A state with c1 in the given status; returns (state, order)."""
    st, b, _ = s.place_order("u1", order_body(ev_order_at))
    o = b["order"]
    cid = o["courier_id"]
    if status in ("to_dropoff", "idle"):
        s.report(cid, rep("picked_up", o["order_id"], o["ready_at"]))
    if status == "idle":
        s.report(cid, rep("delivered", o["order_id"], o["ready_at"] + 100))
    return cid, o


class ReportTable(unittest.TestCase):
    def test_every_cell(self):
        for status in ("idle", "to_pickup", "to_dropoff"):
            for event in ("picked_up", "delivered"):
                for idkind in ("current", "other", "unknown"):
                    for early in (True, False):
                        s = State.from_reset(reset_body(couriers=1))
                        cid, o = to_state(s, status)
                        # a second order for the "other" id: placed so it stays undispatched or dispatched elsewhere
                        s2 = State.from_reset(reset_body(couriers=2))
                        s2.place_order("u2", order_body(900))
                        other = "ord-0000001"
                        oid = {"current": o["order_id"], "other": other, "unknown": "ord-missing"}[idkind]
                        if status == "idle":
                            cur = None
                        else:
                            cur = o["order_id"]
                        at = max(s.max_at, o["ready_at"] - (1 if early else 0) if early else o["ready_at"])
                        at = max(at, s.max_at)
                        if early and status == "to_pickup":
                            at = s.max_at  # < ready_at
                        if idkind == "other" and cur == other:
                            continue
                        exp = None
                        if cur is None or oid != cur:
                            exp = "wrong_order"
                        elif event == "picked_up" and status != "to_pickup":
                            exp = "wrong_state"
                        elif event == "delivered" and status != "to_dropoff":
                            exp = "wrong_state"
                        elif event == "picked_up" and at < o["ready_at"]:
                            exp = "not_ready"
                        label = (status, event, idkind, early)
                        before = copy.deepcopy(s.to_doc())
                        if exp:
                            self.assertEqual(err(s.report, cid, rep(event, oid, at)), (409, exp), label)
                            self.assertEqual(s.to_doc(), before, label)
                        else:
                            st, body, _ = s.report(cid, rep(event, oid, at))
                            self.assertEqual(st, 200, label)

    def test_effects(self):
        s = State.from_reset(reset_body(couriers=1))
        cid, o = to_state(s, "to_pickup")
        st, body, _ = s.report(cid, rep("picked_up", o["order_id"], o["ready_at"] + 5))
        self.assertEqual(body["courier"]["status"], "to_dropoff")
        self.assertEqual(body["courier"]["location"], {"x": 10, "y": 12})
        self.assertEqual(body["dispatches"], [])
        self.assertEqual(s.get_order(o["order_id"])[1]["picked_up_at"], o["ready_at"] + 5)
        self.assertEqual(s.get_order(o["order_id"])[1]["status"], "picked_up")
        st, body, _ = s.report(cid, rep("delivered", o["order_id"], o["ready_at"] + 400))
        self.assertEqual(body["courier"], {"courier_id": cid, "status": "idle", "location": {"x": 30, "y": 18},
                                           "order_id": None, "delivered_count": 1})
        od = s.get_order(o["order_id"])[1]
        self.assertEqual((od["status"], od["delivered_at"]), ("delivered", o["ready_at"] + 400))
        self.assertEqual(s.ledger({"limit": 50})[1]["entries"],
                         [{"order_id": o["order_id"], "courier_id": cid, "restaurant_id": "r1", "price": 8400,
                           "restaurant": 5880, "courier": 860, "platform": 1660}])

    def test_delivered_courier_redispatched_same_response(self):
        s = State.from_reset(reset_body(couriers=1))
        cid, o1 = to_state(s, "to_dropoff")
        st, b2, _ = s.place_order("u2", order_body(o1["ready_at"] + 1, price=9000))
        # only courier is busy: order queues (or is refused); skip if refused
        if st == 201 and b2["dispatches"] == []:
            st, body, _ = s.report(cid, rep("delivered", o1["order_id"], o1["ready_at"] + 300))
            self.assertEqual(body["dispatches"], [{"courier_id": cid, "order_id": b2["order"]["order_id"]}])
            self.assertEqual(body["courier"]["status"], "to_pickup")
            self.assertEqual(body["courier"]["order_id"], b2["order"]["order_id"])
            self.assertEqual(body["courier"]["delivered_count"], 1)


class Guards(unittest.TestCase):
    def setUp(self):
        self.s = State.from_reset(reset_body(couriers=3))

    def test_dispatch_guard_drops_bad_dispatches(self):
        s = self.s
        calls = []

        def pol(view, event, deadline):
            calls.append(event["kind"])
            oid = event["order"]["order_id"] if event["kind"] == "order" else None
            if event["kind"] == "order":
                return {"accept": True, "queues": {"c2": [oid, oid, "ghost"], "zz": [oid]},
                        "dispatches": [["c9", oid], ["c1", "ghost"], ["c1", oid], ["c1", oid], ["c2", oid]]}
            return {"queues": {}, "dispatches": [["c1", "ord-0000001"]]}

        with fake_policy(pol):
            st, b, _ = s.place_order("u1", order_body(100))
            self.assertEqual(b["dispatches"], [{"courier_id": "c1", "order_id": "ord-0000001"}])
            self.assertEqual(s.queues, {})
            # c1 is busy now: a second dispatch for it (and a dispatched order) is dropped
            st, b, _ = s.tick({"at": 101})
            self.assertEqual(b["dispatches"], [])

    def test_dispatch_guard_nonidle_and_twice(self):
        s = self.s
        with fake_policy(lambda v, e, d: {"accept": True, "queues": {}, "dispatches": [
                ["c1", e["order"]["order_id"]], ["c1", e["order"]["order_id"]]]}):
            st, b, _ = s.place_order("u1", order_body(1))
            self.assertEqual(len(b["dispatches"]), 1)
        with fake_policy(lambda v, e, d: {"queues": {}, "dispatches": [["c1", "ord-0000001"]]}):
            self.assertEqual(s.tick({"at": 2})[1]["dispatches"], [])

    def test_decision_garbage_tolerated(self):
        s = self.s
        for dec in ({"accept": True}, {"accept": True, "queues": None, "dispatches": None},
                    {"accept": True, "queues": {"c1": "abc"}, "dispatches": [1, [1], "x", None]}):
            with fake_policy(lambda v, e, d, dec=dec: dict(dec)):
                s = State.from_reset(reset_body())
                st, b, _ = s.place_order("u1", order_body(1))
                self.assertEqual(st, 201)
        with fake_policy(lambda v, e, d: {"accept": "yes", "queues": {}, "dispatches": []}):
            self.assertEqual(err(State.from_reset(reset_body()).place_order, "u1", order_body(1)), (409, "no_capacity"))

    def test_overdue_guard(self):
        s = self.s
        # policy accepts but never queues or dispatches
        with fake_policy(lambda v, e, d: {"accept": e["kind"] == "order", "queues": {}, "dispatches": []}):
            ids = []
            for at, rid in ((10, "r1"), (10, "r2"), (11, "r1")):
                st, b, _ = s.place_order("u1", order_body(at, rid=rid))
                self.assertEqual(b["dispatches"], [])
                ids.append(b["order"])
            self.assertEqual(s.tick({"at": 20})[1]["dispatches"], [])
            first = min(ids, key=lambda o: (o["promised_by"], o["order_id"]))
            # exactly at promised_by of the first (R1-1): it goes to the nearest idle courier
            st, b, _ = s.tick({"at": first["promised_by"]})
            r = s.restaurants[first["restaurant_id"]]
            near = min(s.couriers, key=lambda c: (money.travel(s.couriers[c]["location"], r), c))
            self.assertEqual(b["dispatches"], [{"courier_id": near, "order_id": first["order_id"]}])
            # far in the future: the rest are dispatched in promised_by order while idle couriers remain
            st, b, _ = s.tick({"at": 10 ** 6})
            self.assertEqual(len(b["dispatches"]), 2)
            self.assertEqual(len({d["courier_id"] for d in b["dispatches"]}), 2)
            self.assertEqual(len(s.pending), 0)

    def test_overdue_guard_tie_lowest_courier_and_limited_by_idle(self):
        body = reset_body(couriers=2)
        for c in body["couriers"]:
            c["location"] = {"x": 50, "y": 50}
        s = State.from_reset(body)
        with fake_policy(lambda v, e, d: {"accept": e["kind"] == "order", "queues": {}, "dispatches": []}):
            for at in (1, 2, 3):
                s.place_order("u1", order_body(at))
            st, b, _ = s.tick({"at": 10 ** 6})
            self.assertEqual([d["courier_id"] for d in b["dispatches"]], ["c1", "c2"])
            self.assertEqual(len(s.pending), 1)  # nobody idle for the third
            self.assertEqual(s.tick({"at": 10 ** 6 + 1})[1]["dispatches"], [])

    def test_overdue_guard_not_before_promised_by(self):
        s = self.s
        with fake_policy(lambda v, e, d: {"accept": e["kind"] == "order", "queues": {}, "dispatches": []}):
            st, b, _ = s.place_order("u1", order_body(10))
            p = b["order"]["promised_by"]
            self.assertEqual(s.tick({"at": p - 1})[1]["dispatches"], [])
            self.assertEqual(len(s.tick({"at": p})[1]["dispatches"]), 1)


class Overrun_(unittest.TestCase):
    def run_with(self, pol, env=None):
        s = State.from_reset(reset_body())
        with fake_policy(pol), mock.patch.dict(os.environ, env or {}):
            st, b, _ = s.place_order("u1", order_body(1))
        return s, st, b

    def test_fallbacks(self):
        def good(v, e, d):
            return {"accept": True, "queues": {}, "dispatches": [["c3", e["order"]["order_id"]]]}

        def raising(v, e, d):
            raise Overrun()

        def broken(v, e, d):
            raise RuntimeError("bug")

        s, st, b = self.run_with(good)
        self.assertEqual(b["dispatches"][0]["courier_id"], "c3")
        self.assertEqual(s.fallbacks, 0)
        for pol, env in ((good, {"DISPATCH_FORCE_OVERRUN": "1"}), (raising, None), (broken, None)):
            s, st, b = self.run_with(pol, env)
            self.assertEqual(st, 201)
            self.assertEqual(s.fallbacks, 1)
            self.assertNotEqual(b["dispatches"][0]["courier_id"], "c3")  # the base decision

    def test_late_return_uses_base(self):
        t = [0.0]
        s = State.from_reset(reset_body())

        def slow(v, e, d):
            t[0] += 1.0
            return {"accept": True, "queues": {}, "dispatches": [["c3", e["order"]["order_id"]]]}

        with fake_policy(slow), mock.patch.object(domain.time, "monotonic", lambda: t[0]):
            st, b, _ = s.place_order("u1", order_body(1))
        self.assertEqual(s.fallbacks, 1)
        self.assertNotEqual(b["dispatches"][0]["courier_id"], "c3")

    def test_deadline_is_absolute_monotonic(self):
        seen = []

        def pol(v, e, d):
            import time
            seen.append(d - time.monotonic())
            return {"accept": True, "queues": {}, "dispatches": []}

        self.run_with(pol)
        self.assertTrue(0.2 < seen[0] <= 0.35, seen)

    def test_base_never_overruns(self):
        s = State.from_reset(reset_body())
        with mock.patch.object(domain, "_select", lambda: ("base", base)), \
                mock.patch.dict(os.environ, {"DISPATCH_FORCE_OVERRUN": "1"}):
            st, b, _ = s.place_order("u1", order_body(1))
        self.assertEqual((st, s.fallbacks), (201, 0))


class View(unittest.TestCase):
    def test_free_at_and_pending(self):
        s = State.from_reset(reset_body(couriers=2))
        captured = []

        def pol(v, e, d):
            captured.append((copy.deepcopy(v), e))
            return {"accept": True, "queues": {}, "dispatches": []} if e["kind"] == "order" else base.decide(v, e, d)

        s.place_order("u1", order_body(100))  # c1 gets it via base
        o = s.orders["ord-0000001"]
        cid = o["courier_id"]
        with fake_policy(pol):
            s.tick({"at": 150})
            s.report(cid, rep("picked_up", o["order_id"], o["ready_at"]))
            s.tick({"at": o["ready_at"] + 1})
        v, e = captured[0]
        c = s.couriers[cid]
        r = s.restaurants["r1"]
        pick = max(100 + money.travel({"x": 3, "y": 40} if cid == "c1" else {"x": 6, "y": 40}, r), o["ready_at"])
        self.assertEqual(v["couriers"][cid]["status"], "to_pickup")
        self.assertEqual(v["couriers"][cid]["free_at"], max(150, pick + money.travel(r, o["dropoff"])))
        self.assertEqual(v["couriers"][cid]["free_location"], o["dropoff"])
        other = "c2" if cid == "c1" else "c1"
        self.assertEqual(v["couriers"][other]["free_at"], 150)
        self.assertEqual(v["couriers"][other]["free_location"], s.couriers[other]["location"])
        self.assertEqual(v["at"], 150)
        self.assertEqual(e, {"kind": "tick", "at": 150})
        v2, e2 = captured[2]
        self.assertEqual(e2["kind"], "tick")
        self.assertEqual(v2["couriers"][cid]["status"], "to_dropoff")
        self.assertEqual(v2["couriers"][cid]["free_at"], max(o["ready_at"] + 1, o["ready_at"] + money.travel(r, o["dropoff"])))

    def test_event_order_candidate(self):
        s = State.from_reset(reset_body())
        got = []

        def pol(v, e, d):
            got.append((v, e))
            return {"accept": False}

        with fake_policy(pol):
            err(s.place_order, "u1", order_body(5, price=2000))
        v, e = got[0]
        self.assertEqual(set(e["order"]), {"order_id", "restaurant_id", "dropoff", "price", "placed_at", "ready_at",
                                           "promised_by"})
        self.assertEqual(e["kind"], "order")
        self.assertNotIn(e["order"]["order_id"], v["pending"])


class Reads(unittest.TestCase):
    def setUp(self):
        p = fake_policy(accept_all)
        p.start()
        self.addCleanup(p.stop)
        self.s = State.from_reset(reset_body(couriers=1))
        self.ids = []
        t = 0
        for i in range(5):
            st, b, _ = self.s.place_order("u1" if i % 2 == 0 else "u2", order_body(t, price=8400))
            if st == 201:
                self.ids.append(b["order"]["order_id"])
            t += 5

    def test_list_paging_and_status(self):
        s = self.s
        allo = s.list_orders({"status": None, "limit": 200, "after": None})[1]
        self.assertEqual([o["order_id"] for o in allo["orders"]], self.ids)
        self.assertFalse(allo["has_more"])
        seen, after = [], None
        while True:
            _, p = s.list_orders({"status": None, "limit": 1, "after": after})
            seen += [o["order_id"] for o in p["orders"]]
            if not p["has_more"]:
                break
            after = seen[-1]
        self.assertEqual(seen, self.ids)
        _, p = s.list_orders({"status": "dispatched", "limit": 50, "after": None})
        self.assertEqual([o["status"] for o in p["orders"]], ["dispatched"] * len(p["orders"]))
        _, p = s.list_orders({"status": "delivered", "limit": 50, "after": None})
        self.assertEqual(p, {"orders": [], "has_more": False})
        # after names an order that does not match the filter: position still the named order's
        first = self.ids[0]
        _, p = s.list_orders({"status": "placed", "limit": 50, "after": first})
        self.assertTrue(all(o["order_id"] > first for o in p["orders"]))
        self.assertEqual(err(s.list_orders, {"status": None, "limit": 5, "after": "zz"}), (422, "validation_failed"))

    def test_has_more_exact(self):
        s = self.s
        n = len(self.ids)
        _, p = s.list_orders({"status": None, "limit": n, "after": None})
        self.assertFalse(p["has_more"])
        _, p = s.list_orders({"status": None, "limit": n - 1, "after": None})
        self.assertTrue(p["has_more"])

    def test_ledger_paging(self):
        s = State.from_reset(reset_body(couriers=3))
        self.assertTrue(hasattr(s, "has_ledger_entry"))
        oids = []
        for i in range(3):
            st, b, _ = s.place_order("u1", order_body(i))
            oids.append((b["order"]["order_id"], b["order"]["courier_id"], b["order"]["ready_at"]))
        # deliver in reverse order of placement
        t = max(r for _, _, r in oids) + 1
        for oid, cid, ready in reversed(oids):
            s.report(cid, rep("picked_up", oid, t))
            s.report(cid, rep("delivered", oid, t + 10))
            t += 20
        _, p = s.ledger({"limit": 50, "after": None})
        self.assertEqual([e["order_id"] for e in p["entries"]], [o for o, _, _ in reversed(oids)])
        _, p = s.ledger({"limit": 2, "after": None})
        self.assertTrue(p["has_more"])
        _, p2 = s.ledger({"limit": 2, "after": p["entries"][-1]["order_id"]})
        self.assertEqual(len(p2["entries"]), 1)
        self.assertFalse(p2["has_more"])
        self.assertEqual(err(s.ledger, {"limit": 5, "after": "ord-missing"}), (422, "validation_failed"))
        undelivered = State.from_reset(reset_body())
        self.assertEqual(undelivered.ledger({"limit": 5, "after": None})[1], {"entries": [], "has_more": False})


class Summary(unittest.TestCase):
    def test_value_cases(self):
        s = State.from_reset(reset_body(couriers=3))
        with fake_policy(lambda v, e, d: {"accept": e["kind"] == "order", "queues": {}, "dispatches": []}):
            pass
        res = {}
        for i, price in enumerate((8400, 2000, 3000)):
            st, b, _ = s.place_order("u1", order_body(i, price=price))
            res[i] = b["order"]
        o0, o1, o2 = res[0], res[1], res[2]
        self.assertEqual(s.summary()[1], {"at": 2, "accepted": 3, "delivered": 0, "value": 0, "restaurant_total": 0,
                                          "courier_total": 0, "platform_total": 0})
        # o0 delivered on time, o1 delivered 900 s late, o2 never delivered
        for o, late in ((o0, -10), (o1, 900)):
            t = o["promised_by"] + late - 100
            t = max(t, o["ready_at"], s.max_at)
            s.report(o["courier_id"], rep("picked_up", o["order_id"], t))
            s.report(o["courier_id"], rep("delivered", o["order_id"], o["promised_by"] + late))
        sm = s.summary()[1]
        self.assertEqual(sm["delivered"], 2)
        self.assertEqual(sm["value"], 8400 + 2000 * 900 // 1800)
        self.assertEqual(sm["restaurant_total"], 5880 + 1400)
        self.assertEqual(sm["restaurant_total"] + sm["courier_total"] + sm["platform_total"], 8400 + 2000)
        # not yet past promised_by + 1800 for o2
        s.tick({"at": o2["promised_by"] + 1800})
        self.assertEqual(s.summary()[1]["value"], 8400 + 1000)
        s.tick({"at": o2["promised_by"] + 1801})
        sm = s.summary()[1]
        self.assertEqual(sm["value"], 8400 + 1000 - 1500)
        self.assertEqual(sm["at"], o2["promised_by"] + 1801)
        # delivering it afterwards leaves its value
        o = o2
        s.report(o["courier_id"], rep("picked_up", o["order_id"], o["promised_by"] + 1900))
        s.report(o["courier_id"], rep("delivered", o["order_id"], o["promised_by"] + 2000))
        self.assertEqual(s.summary()[1]["value"], 8400 + 1000 - 1500)

    def test_late_over_limit_delivered(self):
        s = State.from_reset(reset_body(couriers=1))
        st, b, _ = s.place_order("u1", order_body(0, price=3001))
        o = b["order"]
        t = o["promised_by"] + 1801
        s.report(o["courier_id"], rep("picked_up", o["order_id"], t))
        s.report(o["courier_id"], rep("delivered", o["order_id"], t))
        self.assertEqual(s.summary()[1]["value"], -1500)


def run_day(seed, couriers=6, orders=60, policy=None):
    """Play a day through the domain with a simulated courier app; returns (state, deltas, log)."""
    rnd = random.Random(seed)
    s = State.from_reset(reset_body(couriers=couriers))
    deltas, log, heap, n = [], [], [], 0
    for i in range(orders):
        heapq.heappush(heap, (rnd.randrange(0, 20000), 1, i, "order", None))
    for t in range(0, 30000, 60):
        heapq.heappush(heap, (t, 2, t, "tick", None))
    seq = 0
    while heap:
        at, _, _, kind, arg = heapq.heappop(heap)
        try:
            if kind == "order":
                rid = rnd.choice(["r1", "r2"])
                st, body, delta = s.place_order("u%d" % rnd.randint(1, 2), order_body(
                    at, rid=rid, price=rnd.randrange(1000, 20000), drop=(rnd.randrange(400), rnd.randrange(400))))
                ds = body["dispatches"]
            elif kind == "tick":
                st, body, delta = s.tick({"at": at})
                ds = body["dispatches"]
            else:
                cid, ev, oid = arg
                st, body, delta = s.report(cid, rep(ev, oid, at))
                ds = body["dispatches"]
                if ev == "picked_up":
                    o = s.orders[oid]
                    heapq.heappush(heap, (at + money.travel(s.restaurants[o["restaurant_id"]], o["dropoff"]), 0,
                                          seq, "report", (cid, "delivered", oid)))
                    seq += 1
        except ApiError as e:
            log.append((kind, e.code))
            continue
        deltas.append(delta)
        log.append((kind, st))
        for d in ds:
            o = s.orders[d["order_id"]]
            c = s.couriers[d["courier_id"]]
            r = s.restaurants[o["restaurant_id"]]
            pick = max(at + money.travel(c["location"], r), o["ready_at"])
            heapq.heappush(heap, (pick, 0, seq, "report", (d["courier_id"], "picked_up", d["order_id"])))
            seq += 1
    return s, deltas, log


def check_invariants(tc, s):
    carrying = {}
    for oid, o in s.orders.items():
        if o["status"] in ("dispatched", "picked_up"):
            tc.assertNotIn(o["courier_id"], carrying)
            carrying[o["courier_id"]] = oid
    for cid, c in s.couriers.items():
        tc.assertEqual(c["order_id"], carrying.get(cid))
        tc.assertEqual(c["status"] == "idle", cid not in carrying)
    for e in s.led:
        tc.assertEqual(e["restaurant"] + e["courier"] + e["platform"], e["price"])
    tc.assertEqual(set(s.pending), {o for o, x in s.orders.items() if x["status"] == "placed"})
    for q in s.queues.values():
        for oid in q:
            tc.assertIn(oid, s.pending)
    idle = [c for c in s.couriers.values() if c["status"] == "idle"]
    if idle:
        tc.assertFalse([o for o in s.pending.values() if o["promised_by"] <= s.max_at])


class Day(unittest.TestCase):
    def test_full_day_invariants_replay_and_doc(self):
        for seed in (1, 2, 3):
            s, deltas, log = run_day(seed)
            self.assertGreater(len(s.led), 5, seed)
            check_invariants(self, s)
            # replay: base reset + every delta
            r = State.from_reset(reset_body(couriers=6))
            for d in copy.deepcopy(deltas):
                r.apply_delta(d)
            self.assertEqual(r.to_doc(), s.to_doc())
            self.assertEqual(r.summary(), s.summary())
            # export / import round trip through JSON
            import json
            doc = json.loads(json.dumps(s.to_doc()))
            i = State.from_doc(doc)
            self.assertEqual(i.to_doc(), s.to_doc())
            self.assertEqual(i.list_orders({"status": None, "limit": 200, "after": None}),
                             s.list_orders({"status": None, "limit": 200, "after": None}))
            # the imported state behaves as the exporting one would
            for st in (s, i):
                st.tick({"at": 40000})
            self.assertEqual(i.to_doc(), s.to_doc())

    def test_deltas_are_json_safe_and_independent(self):
        import json
        s, deltas, _ = run_day(5, orders=20)
        json.dumps(deltas)
        before = json.dumps(s.to_doc(), sort_keys=True)
        deltas[0]["orders"].clear()
        self.assertEqual(json.dumps(s.to_doc(), sort_keys=True), before)

    def test_response_bodies_do_not_alias_state(self):
        s = State.from_reset(reset_body())
        st, body, _ = s.place_order("u1", order_body(1))
        body["order"]["status"] = "hacked"
        body["order"]["dropoff"]["x"] = 5
        self.assertEqual(s.get_order(body["order"]["order_id"])[1]["status"], "dispatched")
        self.assertEqual(s.get_order(body["order"]["order_id"])[1]["dropoff"], {"x": 30, "y": 18})


class FromDocRejects(unittest.TestCase):
    def setUp(self):
        s, _, _ = run_day(7, orders=30)
        import json
        self.doc = json.loads(json.dumps(s.to_doc()))

    def bad(self, mut):
        doc = copy.deepcopy(self.doc)
        mut(doc)
        with self.assertRaises(ValueError):
            State.from_doc(doc)

    def test_garbage(self):
        for d in (None, [], "x", 1, {}, {"format": "x"}, {"state": 1}):
            with self.assertRaises(ValueError):
                State.from_doc(d)

    def test_mutations(self):
        self.bad(lambda d: d.pop("orders"))
        self.bad(lambda d: d.update(extra=1))
        self.bad(lambda d: d.update(max_at=-1))
        self.bad(lambda d: d.update(max_at="3"))
        self.bad(lambda d: d.update(next_seq=0))
        self.bad(lambda d: d["orders"][0].update(status="bogus"))
        self.bad(lambda d: d["orders"][0].update(price=5))
        self.bad(lambda d: d["orders"][0].update(customer_id="nobody"))
        self.bad(lambda d: d["orders"][0].update(ready_at=1))
        self.bad(lambda d: d["orders"][0].pop("price"))
        self.bad(lambda d: d["ledger"][0].update(platform=1))
        self.bad(lambda d: d["ledger"].append(copy.deepcopy(d["ledger"][0])))
        self.bad(lambda d: d["ledger"].pop())
        self.bad(lambda d: d["orders"].reverse())
        self.bad(lambda d: next(iter(d["couriers"].values())).update(status="to_pickup", order_id="ord-9999999"))
        self.bad(lambda d: next(iter(d["couriers"].values())).update(token="tc2"))
        self.bad(lambda d: d.update(ops_token="tc1"))
        self.bad(lambda d: d["queues"].update(c1=["ghost"]))
        self.bad(lambda d: d["customers"].update(u1=""))
        self.bad(lambda d: d["restaurants"]["r1"].update(x=400))


if __name__ == "__main__":
    unittest.main()
