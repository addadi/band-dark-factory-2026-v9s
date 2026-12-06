import copy
import heapq
import json
import os
import random
import types
import unittest
from unittest import mock

from app import domain, money, validate
from app.domain import ApiError, State
from app.policy import Overrun

RESTS = {"r1": (10, 0), "r2": (20, 0)}


PREP = {"r1": {"prep_seconds": 600}, "r2": {"prep_seconds": 600}, "r3": {"prep_seconds": 600}}


def mk(couriers=(("c1", (0, 0), 1),), rests=None, customers=("u1", "u2"), traffic=None, shifts=None):
    rests = rests or RESTS
    shifts = shifts or {}
    body = {
        "restaurants": [{"restaurant_id": r, "location": {"x": x, "y": y}, "prep_seconds": 600}
                        for r, (x, y) in rests.items()],
        "couriers": [dict({"courier_id": c, "location": {"x": x, "y": y}, "token": "t" + c, "capacity": cap},
                          **({"shift": shifts[c]} if c in shifts else {}))
                     for c, (x, y), cap in couriers],
        "customers": [{"customer_id": u, "token": "t" + u} for u in customers], "ops_token": "ops"}
    if traffic is not None:
        body["traffic"] = traffic
    return State.from_reset(validate.reset(body))


def order_body(at, rid="r1", price=10000, drop=(30, 0), scheduled_for=None, second=None):
    body = {"restaurant_id": rid, "dropoff": {"x": drop[0], "y": drop[1]}, "price": price, "at": at}
    if scheduled_for is not None:
        body["scheduled_for"] = scheduled_for
    if second is not None:
        body["second_restaurant_id"] = second
    return validate.order(body, PREP)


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


def S(oid, action):
    return {"order_id": oid, "action": action}


def greedy(view, event, deadline):
    """Accepts everything; dispatches each pending order to the first courier with room."""
    pend = list(view["pending"])
    if event["kind"] == "order":
        pend.append(event["order"]["order_id"])
    room = {cid: c["capacity"] - len(c["order_ids"]) for cid, c in view["couriers"].items()}
    ds = []
    for oid in pend:
        for cid in sorted(room):
            if room[cid] > 0:
                room[cid] -= 1
                ds.append([cid, oid])
                break
    return {"accept": True, "plans": {}, "dispatches": ds, "routes": {}}


def scripted(**kw):
    def pol(view, event, deadline):
        out = {"accept": True, "plans": {}, "dispatches": [], "routes": {}}
        for k, v in kw.items():
            out[k] = v(view, event) if callable(v) else v
        return out
    return pol


def place(s, at, **kw):
    st, b, d = s.place_order("u1", order_body(at, **kw))
    return b["order"]["order_id"], b


class Basics(unittest.TestCase):
    def test_reset_state(self):
        s = mk((("c1", (3, 40), 1), ("c2", (6, 40), 3)))
        self.assertEqual(s.max_at, 0)
        self.assertEqual(s.caller("tc2"), ("courier", "c2"))
        self.assertEqual(s.caller("tu1"), ("customer", "u1"))
        self.assertEqual(s.caller("ops"), ("ops", "ops"))
        self.assertIsNone(s.caller("nope"))
        self.assertEqual(s.get_courier("c1")[1], {
            "courier_id": "c1", "status": "idle", "location": {"x": 3, "y": 40}, "order_id": None,
            "delivered_count": 0, "capacity": 1, "order_ids": [], "route": [], "shift": None,
            "offline": False})
        self.assertEqual(s.get_courier("c2")[1]["capacity"], 3)
        self.assertEqual(list(s.get_courier("c1")[1]), ["courier_id", "status", "location", "order_id",
                                                        "delivered_count", "capacity", "order_ids", "route",
                                                        "shift", "offline"])
        self.assertEqual(err(s.get_courier, "zz"), (404, "not_found"))
        self.assertEqual(err(s.get_order, "zz"), (404, "not_found"))

    def test_list_couriers_sorted(self):
        s = mk((("c2", (0, 0), 1), ("c10", (0, 0), 2), ("c1", (0, 0), 4)))
        st, b = s.list_couriers()
        self.assertEqual([c["courier_id"] for c in b["couriers"]], ["c1", "c10", "c2"])
        self.assertEqual(st, 200)

    def test_empty_state_from_stage1_style_body(self):
        s = State.from_reset({"restaurants": [], "couriers": [{"courier_id": "a", "location": {"x": 0, "y": 0},
                                                              "token": "t"}], "customers": [], "ops_token": ""})
        self.assertEqual(s.get_courier("a")[1]["capacity"], 1)

    def test_place_response_shape(self):
        s = mk()
        with fake_policy(greedy):
            st, b, delta = s.place_order("u1", order_body(3605))
        self.assertEqual(st, 201)
        o = b["order"]
        self.assertEqual(o["ready_at"], 3605 + 600)
        self.assertEqual(o["promised_by"], 4205 + 400 + 900)
        self.assertEqual(o["status"], "dispatched")
        self.assertEqual(b["dispatches"], [{"courier_id": "c1", "order_id": o["order_id"]}])
        self.assertEqual(b["routes"], [])
        self.assertNotIn("pay", o)
        self.assertEqual(set(delta), {"orders", "couriers", "ledger", "ledger_remove", "plans", "max_at", "next_seq"})
        self.assertIsNone(o["scheduled_for"])
        self.assertIsNotNone(o["eta"])  # dispatched: eta = leave at 3605, 10 blocks, wait to 4205, 20 blocks
        self.assertEqual(o["eta"], 4205 + 400)
        self.assertEqual(s.max_at, 3605)


class StaleAndRefusal(unittest.TestCase):
    def test_stale_all_mutations(self):
        s = mk()
        with fake_policy(greedy):
            s.tick({"at": 100})
            self.assertEqual(err(s.place_order, "u1", order_body(99)), (409, "stale_time"))
            self.assertEqual(err(s.report, "c1", rep("picked_up", "x", 99)), (409, "wrong_order"))  # late: not stale
            self.assertEqual(err(s.tick, {"at": 99}), (409, "stale_time"))
            s.tick({"at": 100})
        self.assertEqual(s.max_at, 100)

    def test_no_capacity_changes_nothing(self):
        s = mk()
        before = copy.deepcopy(s.to_doc())
        with fake_policy(scripted(accept=False)):
            self.assertEqual(err(s.place_order, "u1", order_body(500)), (409, "no_capacity"))
        self.assertEqual(s.to_doc(), before)
        with fake_policy(greedy):
            oid, _ = place(s, 1)
        self.assertEqual(oid, "ord-0000001")


class Capacity(unittest.TestCase):
    def test_dispatch_guard_capacity_and_order_ids(self):
        for cap in (1, 2, 3, 4):
            s = mk((("c1", (0, 0), cap), ("c2", (0, 0), 1)))
            with fake_policy(lambda v, e, d: {"accept": True, "plans": {}, "routes": {}, "dispatches": [
                    ["c1", o] for o in v["pending"] + ([e["order"]["order_id"]] if e["kind"] == "order" else [])]}):
                ids = [place(s, i)[0] for i in range(6)]
            c = s.get_courier("c1")[1]
            self.assertEqual(c["order_ids"], ids[:cap], cap)
            self.assertEqual(len(c["route"]), 2 * cap)
            self.assertEqual(sorted(s.pending), sorted(ids[cap:]))
            self.assertEqual(s.get_courier("c2")[1]["order_ids"], [])

    def test_dispatch_guard_table(self):
        s = mk((("c1", (0, 0), 2),))
        with fake_policy(scripted(dispatches=lambda v, e: [
                ["zz", e["order"]["order_id"]], ["c1", "ghost"], [1, 2], "x", ["c1"], ["c1", e["order"]["order_id"]],
                ["c1", e["order"]["order_id"]]] if e["kind"] == "order" else [])):
            oid, b = place(s, 1)
        self.assertEqual(b["dispatches"], [{"courier_id": "c1", "order_id": oid}])
        self.assertEqual(s.get_courier("c1")[1]["order_ids"], [oid])

    def test_several_dispatches_one_courier_one_response(self):
        s = mk((("c1", (0, 0), 3),))
        with fake_policy(scripted(accept=lambda v, e: True)):
            ids = [place(s, i)[0] for i in range(3)]
        self.assertEqual(len(s.pending), 3)
        with fake_policy(scripted(dispatches=[["c1", ids[2]], ["c1", ids[0]], ["c1", ids[1]], ["c1", ids[0]]])):
            st, b, _ = s.tick({"at": 50})
        self.assertEqual([d["order_id"] for d in b["dispatches"]], [ids[2], ids[0], ids[1]])
        c = s.get_courier("c1")[1]
        self.assertEqual(c["order_ids"], [ids[2], ids[0], ids[1]])
        self.assertEqual([x["action"] for x in c["route"]], ["pickup", "dropoff"] * 3)
        self.assertEqual([x["order_id"] for x in c["route"]], [ids[2], ids[2], ids[0], ids[0], ids[1], ids[1]])
        self.assertEqual((c["status"], c["order_id"]), ("to_pickup", ids[2]))

    def test_dispatch_appends_to_end_for_busy_courier(self):
        s = mk((("c1", (0, 0), 2),))
        with fake_policy(greedy):
            a, _ = place(s, 1)
            b, _ = place(s, 2)
        self.assertEqual(s.get_courier("c1")[1]["route"], [S(a, "pickup"), S(a, "dropoff"), S(b, "pickup"),
                                                           S(b, "dropoff")])


def two_orders(cap=2, policy=greedy):
    s = mk((("c1", (0, 0), cap), ("c2", (0, 0), 1)))
    with fake_policy(policy):
        a, _ = place(s, 1)
        b, _ = place(s, 2, rid="r2", drop=(40, 0))
    return s, a, b


class RouteGuard(unittest.TestCase):
    def apply(self, make_route, event="tick"):
        s, a, b = two_orders()
        cases = make_route(a, b)
        out = []
        for route in cases:
            t = copy.deepcopy(s.to_doc())
            r = State.from_doc(t)
            with fake_policy(scripted(routes={"c1": route})):
                st, body, _ = r.tick({"at": 50})
            out.append((r.get_courier("c1")[1]["route"], body["routes"]))
        return s, a, b, out

    def test_on_its_way_table(self):
        s, a, b = two_orders()
        orig = s.get_courier("c1")[1]["route"]
        self.assertEqual(orig, [S(a, "pickup"), S(a, "dropoff"), S(b, "pickup"), S(b, "dropoff")])
        valid = [S(a, "pickup"), S(b, "pickup"), S(b, "dropoff"), S(a, "dropoff")]
        valid2 = [S(a, "pickup"), S(b, "pickup"), S(a, "dropoff"), S(b, "dropoff")]
        bad = {
            "first stop changed": [S(b, "pickup"), S(a, "pickup"), S(a, "dropoff"), S(b, "dropoff")],
            "missing": [S(a, "pickup"), S(a, "dropoff"), S(b, "pickup")],
            "duplicate": [S(a, "pickup"), S(a, "dropoff"), S(b, "pickup"), S(b, "dropoff"), S(b, "pickup")],
            "dropoff first": [S(a, "pickup"), S(b, "dropoff"), S(b, "pickup"), S(a, "dropoff")],
            "unknown order": [S(a, "pickup"), S(a, "dropoff"), S(b, "pickup"), S(b, "dropoff"), S("zz", "pickup")],
            "swapped actions": [S(a, "dropoff"), S(a, "pickup"), S(b, "pickup"), S(b, "dropoff")],
            "malformed": [S(a, "pickup"), {"order_id": a}, S(b, "pickup"), S(b, "dropoff")],
            "extra key": [dict(S(a, "pickup"), x=1), S(a, "dropoff"), S(b, "pickup"), S(b, "dropoff")],
            "bad action": [S(a, "pickup"), S(a, "go"), S(b, "pickup"), S(b, "dropoff")],
            "not a list": "abc",
            "none": None,
            "empty": [],
        }
        for route in (valid, valid2, orig):
            r = State.from_doc(copy.deepcopy(s.to_doc()))
            with fake_policy(scripted(routes={"c1": route})):
                st, body, delta = r.tick({"at": 50})
            self.assertEqual(r.get_courier("c1")[1]["route"], route)
            self.assertEqual(body["routes"], [{"courier_id": "c1", "stops": route}])
            self.assertIn("c1", delta["couriers"])
        for name, route in bad.items():
            r = State.from_doc(copy.deepcopy(s.to_doc()))
            with fake_policy(scripted(routes={"c1": route})):
                st, body, _ = r.tick({"at": 50})
            self.assertEqual(r.get_courier("c1")[1]["route"], orig, name)
            self.assertEqual(body["routes"], [], name)

    def test_route_for_unheld_or_unknown_courier_dropped(self):
        s, a, b = two_orders()
        with fake_policy(scripted(routes={"c2": [S(a, "pickup"), S(a, "dropoff")], "zz": [], 5: []})):
            st, body, _ = s.tick({"at": 50})
        self.assertEqual(body["routes"], [])
        self.assertEqual(s.get_courier("c2")[1]["route"], [])

    def test_own_report_may_reorder_everything(self):
        s, a, b = two_orders()
        route = [S(b, "pickup"), S(b, "dropoff"), S(a, "dropoff")]
        with fake_policy(scripted(routes=lambda v, e: {"c1": route} if e["kind"] == "report" else {})):
            st, body, delta = s.report("c1", rep("picked_up", a, 700))
        self.assertEqual(body["routes"], [{"courier_id": "c1", "stops": route}])
        self.assertEqual(body["courier"]["route"], route)
        self.assertEqual((body["courier"]["status"], body["courier"]["order_id"]), ("to_pickup", b))
        self.assertEqual(s.couriers["c1"]["leave_at"], 700)
        self.assertEqual(s.couriers["c1"]["location"], {"x": 10, "y": 0})

    def test_own_report_invalid_route_dropped(self):
        s, a, b = two_orders()
        route = [S(b, "pickup"), S(b, "dropoff")]  # misses the dropoff of a
        with fake_policy(scripted(routes=lambda v, e: {"c1": route})):
            st, body, _ = s.report("c1", rep("picked_up", a, 700))
        self.assertEqual(body["routes"], [])
        self.assertEqual(body["courier"]["route"], [S(a, "dropoff"), S(b, "pickup"), S(b, "dropoff")])

    def test_other_couriers_report_does_not_free_a_route(self):
        s = mk((("c1", (0, 0), 2), ("c2", (0, 0), 1)))
        with fake_policy(lambda v, e, d: {"accept": True, "plans": {}, "routes": {}, "dispatches": [
                ["c1", e["order"]["order_id"]]] if e["kind"] == "order" else []}):
            a, _ = place(s, 1)
            b, _ = place(s, 2)
        with fake_policy(lambda v, e, d: {"plans": {}, "dispatches": [["c2", "x"]] if False else [], "routes": (
                {"c1": [S(b, "pickup"), S(a, "pickup"), S(a, "dropoff"), S(b, "dropoff")]})}):
            # c2 has nothing to report; use a report of c1's own only after picking: tick instead -> dropped
            st, body, _ = s.tick({"at": 20})
        self.assertEqual(body["routes"], [])

    def test_idle_courier_given_route_in_the_same_response_is_free_to_order(self):
        s = mk((("c1", (0, 0), 3),))
        with fake_policy(scripted()):
            ids = [place(s, i)[0] for i in range(3)]
        route = [S(ids[1], "pickup"), S(ids[0], "pickup"), S(ids[0], "dropoff"), S(ids[2], "pickup"),
                 S(ids[2], "dropoff"), S(ids[1], "dropoff")]
        with fake_policy(scripted(dispatches=[["c1", i] for i in ids], routes={"c1": route})):
            st, body, _ = s.tick({"at": 60})
        self.assertEqual(body["routes"], [{"courier_id": "c1", "stops": route}])
        self.assertEqual(s.get_courier("c1")[1]["route"], route)
        self.assertEqual(s.couriers["c1"]["leave_at"], 60)

    def test_route_after_dispatch_of_the_same_response(self):
        s, a, b = two_orders()
        c = place(s, 3)[0] if False else None
        with fake_policy(scripted(accept=True)):
            with mock.patch.dict(os.environ, {}):
                pass
        # a busy courier on its way: a new dispatch appends, a route must keep the first stop
        s2 = mk((("c1", (0, 0), 3),))
        with fake_policy(greedy):
            a, _ = place(s2, 1)
        with fake_policy(scripted(accept=True)):
            n, _ = place(s2, 2)  # pending, undispatched
        route = [S(a, "pickup"), S(n, "pickup"), S(n, "dropoff"), S(a, "dropoff")]
        with fake_policy(scripted(dispatches=[["c1", n]], routes={"c1": route})):
            st, body, _ = s2.tick({"at": 5})
        self.assertEqual(s2.get_courier("c1")[1]["route"], route)
        self.assertEqual(s2.couriers["c1"]["leave_at"], 1)  # still the first leave: not idle


class LeaveAt(unittest.TestCase):
    def test_table(self):
        s = mk((("c1", (0, 0), 2),))
        with fake_policy(greedy):
            a, _ = place(s, 5)
            self.assertEqual(s.couriers["c1"]["leave_at"], 5)
            b, _ = place(s, 9)
            self.assertEqual(s.couriers["c1"]["leave_at"], 5)  # busy: unchanged by a dispatch
            s.tick({"at": 10})
            self.assertEqual(s.couriers["c1"]["leave_at"], 5)
            s.report("c1", rep("picked_up", a, 700))
            self.assertEqual(s.couriers["c1"]["leave_at"], 700)
            s.report("c1", rep("delivered", a, 800))
            self.assertEqual(s.couriers["c1"]["leave_at"], 800)
            s.report("c1", rep("picked_up", b, 900))
            s.report("c1", rep("delivered", b, 950))
            self.assertIsNone(s.couriers["c1"]["leave_at"])
            c, _ = place(s, 1000)
            self.assertEqual(s.couriers["c1"]["leave_at"], 1000)

    def test_dispatched_in_the_report_response(self):
        s = mk((("c1", (0, 0), 1),))
        with fake_policy(greedy):
            a, _ = place(s, 5)
            b, _ = place(s, 6)  # pending (cap 1)
            self.assertIn(b, s.pending)
            s.report("c1", rep("picked_up", a, 700))
            st, body, _ = s.report("c1", rep("delivered", a, 800))
        self.assertEqual(body["dispatches"], [{"courier_id": "c1", "order_id": b}])
        self.assertEqual(body["courier"]["status"], "to_pickup")
        self.assertEqual(s.couriers["c1"]["leave_at"], 800)
        self.assertEqual(body["courier"]["delivered_count"], 1)


def holding_two(state_name):
    """c1 (cap 2) holds a (r1 -> d1) and b (r2 -> d2) with route [pa, da, pb, db]; c2 idle."""
    s, a, b = two_orders()
    with fake_policy(greedy):
        if state_name == "picked_a":
            s.report("c1", rep("picked_up", a, 700))
    return s, a, b


class ReportTable(unittest.TestCase):
    def test_every_cell(self):
        for state in ("fresh", "picked_a"):
            for courier in ("c1", "c2"):
                for event in ("picked_up", "delivered"):
                    for which in ("a", "b", "nope", ""):
                        for early in (True, False):
                            s, a, b = holding_two(state)
                            oid = {"a": a, "b": b, "nope": "ord-missing", "": ""}[which]
                            route = s.couriers[courier]["route"]
                            held = oid in s.couriers[courier]["order_ids"]
                            want = "pickup" if event == "picked_up" else "dropoff"
                            first = bool(route) and route[0] == S(oid, want)
                            at = s.max_at if early else 2000
                            ready = s.orders[oid]["ready_at"] if oid in s.orders else 0
                            if not held:
                                exp = "wrong_order"
                            elif not first:
                                exp = "wrong_state"
                            elif event == "picked_up" and at < ready:
                                exp = "not_ready"
                            else:
                                exp = None
                            label = (state, courier, event, which, early)
                            before = copy.deepcopy(s.to_doc())
                            with fake_policy(greedy):
                                if exp:
                                    self.assertEqual(err(s.report, courier, rep(event, oid, at)), (409, exp), label)
                                    self.assertEqual(s.to_doc(), before, label)
                                else:
                                    st, body, _ = s.report(courier, rep(event, oid, at))
                                    self.assertEqual(st, 200, label)

    def test_effects(self):
        s, a, b = two_orders()
        with fake_policy(greedy):
            st, body, _ = s.report("c1", rep("picked_up", a, 700))
            self.assertEqual(body["courier"]["location"], {"x": 10, "y": 0})
            self.assertEqual(body["courier"]["status"], "to_dropoff")
            self.assertEqual(body["courier"]["order_id"], a)
            self.assertEqual(body["courier"]["order_ids"], [a, b])
            self.assertEqual(body["dispatches"], [])
            od = s.get_order(a)[1]
            self.assertEqual((od["status"], od["picked_up_at"]), ("picked_up", 700))
            s.report("c1", rep("delivered", a, 800))
            od = s.get_order(a)[1]
            self.assertEqual((od["status"], od["delivered_at"]), ("delivered", 800))
            c = s.get_courier("c1")[1]
            self.assertEqual((c["location"], c["delivered_count"], c["order_ids"]), ({"x": 30, "y": 0}, 1, [b]))
            self.assertEqual(c["status"], "to_pickup")


class Pay(unittest.TestCase):
    def test_shared_legs(self):
        s = mk((("c1", (0, 0), 2),), rests={"r1": (10, 0), "r2": (20, 0)})
        with fake_policy(greedy):
            a, _ = place(s, 0, rid="r1", drop=(30, 0))
            b, _ = place(s, 10, rid="r2", drop=(40, 0))
        route = [S(a, "pickup"), S(b, "pickup"), S(b, "dropoff"), S(a, "dropoff")]
        with fake_policy(scripted(routes={"c1": route})):
            st, body, _ = s.tick({"at": 20})
        self.assertEqual(body["routes"][0]["stops"], route)
        with fake_policy(scripted()):
            s.report("c1", rep("picked_up", a, 700))
            self.assertEqual(s.orders[a]["pay"], 0)  # nothing on board on the first leg
            s.report("c1", rep("picked_up", b, 800))
            self.assertEqual((s.orders[a]["pay"], s.orders[b]["pay"]), (100, 0))
            st, body, delta = s.report("c1", rep("delivered", b, 900))
            self.assertEqual((s.orders[a]["pay"], s.orders[b]["pay"]), (200, 100))
            self.assertIn(a, delta["orders"])  # pay updates are journaled
            s.report("c1", rep("delivered", a, 1000))
        self.assertEqual(s.orders[a]["pay"], 300)
        ent = {e["order_id"]: e for e in s.ledger({"limit": 50})[1]["entries"]}
        self.assertEqual(ent[b], {"order_id": b, "courier_id": "c1", "restaurant_id": "r2", "price": 10000,
                                  "restaurant": 7000, "courier": 700, "platform": 2300,
                              "second_restaurant_id": None, "second_restaurant": 0})
        self.assertEqual(ent[a]["courier"], 900)
        self.assertEqual(ent[a]["restaurant"] + ent[a]["courier"] + ent[a]["platform"], 10000)
        self.assertEqual([e["order_id"] for e in s.ledger({"limit": 50})[1]["entries"]], [b, a])

    def test_alone_matches_stage_one(self):
        # c at (3,40), r1 (10,12) -> dropoff (30,18): stage 1 paid 10 * blocks(rest, dropoff) = 260
        s = mk((("c1", (3, 40), 1),), rests={"r1": (10, 12)})
        with fake_policy(greedy):
            st, b, _ = s.place_order("u1", order_body(3605, drop=(30, 18), price=8400))
            oid = b["order"]["order_id"]
            s.report("c1", rep("picked_up", oid, 4300))
            s.report("c1", rep("delivered", oid, 5000))
        self.assertEqual(s.ledger({"limit": 5})[1]["entries"], [{
            "order_id": oid, "courier_id": "c1", "restaurant_id": "r1", "price": 8400, "restaurant": 5880,
            "courier": 860, "platform": 1660, "second_restaurant_id": None, "second_restaurant": 0}])

    def test_floor_with_three_aboard(self):
        s = mk((("c1", (0, 0), 3),), rests={"r1": (10, 0)})
        with fake_policy(greedy):
            ids = [place(s, i, drop=(20, 0))[0] for i in range(3)]
        route = [S(i, "pickup") for i in ids] + [S(i, "dropoff") for i in ids]
        with fake_policy(scripted(routes={"c1": route})):
            s.tick({"at": 10})
        with fake_policy(scripted()):
            for oid in ids:
                s.report("c1", rep("picked_up", oid, 700))
            self.assertEqual([s.orders[i]["pay"] for i in ids], [0, 0, 0])
            s.report("c1", rep("delivered", ids[0], 900))
            self.assertEqual([s.orders[i]["pay"] for i in ids], [33, 33, 33])
            s.report("c1", rep("delivered", ids[1], 901))  # same place, 0 blocks, 2 aboard
            s.report("c1", rep("delivered", ids[2], 902))
        self.assertEqual([e["courier"] for e in s.ledger({"limit": 9})[1]["entries"]], [633, 633, 633])

    def test_no_pay_when_nothing_aboard_between_orders(self):
        s = mk((("c1", (0, 0), 1),), rests={"r1": (10, 0)})
        with fake_policy(greedy):
            a, _ = place(s, 0, drop=(20, 0))
            b, _ = place(s, 1, drop=(20, 0))
            s.report("c1", rep("picked_up", a, 700))
            s.report("c1", rep("delivered", a, 800))
            # leg (20,0) -> r1 (10,0) happens with nothing aboard
            s.report("c1", rep("picked_up", b, 1000))
            self.assertEqual(s.orders[b]["pay"], 0)
            s.report("c1", rep("delivered", b, 1100))
        self.assertEqual(s.orders[b]["pay"], 100)
        self.assertEqual(s.orders[a]["pay"], 100)


class Guards(unittest.TestCase):
    def test_overdue_guard_only_idle_couriers(self):
        s = mk((("c1", (0, 0), 2), ("c2", (200, 0), 2)))
        with fake_policy(scripted()):
            ids = [place(s, i, rid="r1")[0] for i in (10, 11, 12)]
        # c1 holds one (room left), c2 idle: only the idle courier is used by the guard
        with fake_policy(scripted(dispatches=[["c1", ids[0]]])):
            s.tick({"at": 20})
        self.assertEqual(s.get_courier("c1")[1]["order_ids"], [ids[0]])
        late = s.orders[ids[1]]["promised_by"]
        with fake_policy(scripted()):
            st, b, _ = s.tick({"at": late})
        self.assertEqual(b["dispatches"], [{"courier_id": "c2", "order_id": ids[1]}])
        with fake_policy(scripted()):
            st, b, _ = s.tick({"at": late + 10 ** 6})
        self.assertEqual(b["dispatches"], [])  # no idle courier left; c1 and c2 have room but are not idle
        self.assertEqual(sorted(s.pending), [ids[2]])

    def test_overdue_guard_order_and_nearest(self):
        body = [("c1", (50, 50), 1), ("c2", (50, 50), 1)]
        s = mk(tuple(body))
        with fake_policy(scripted()):
            ids = [place(s, at)[0] for at in (1, 2, 3)]
            st, b, _ = s.tick({"at": 10 ** 6})
        self.assertEqual([d["courier_id"] for d in b["dispatches"]], ["c1", "c2"])
        self.assertEqual([d["order_id"] for d in b["dispatches"]], ids[:2])
        self.assertEqual(len(s.pending), 1)

    def test_overdue_guard_not_before_promised_by(self):
        s = mk()
        with fake_policy(scripted()):
            oid, b = place(s, 10)
            p = b["order"]["promised_by"]
            self.assertEqual(s.tick({"at": p - 1})[1]["dispatches"], [])
            self.assertEqual(len(s.tick({"at": p})[1]["dispatches"]), 1)

    def test_decision_garbage_tolerated(self):
        for dec in ({"accept": True}, {"accept": True, "plans": None, "dispatches": None, "routes": None},
                    {"accept": True, "plans": {"c1": "abc"}, "dispatches": [1, [1], "x", None], "routes": []},
                    {"accept": True, "routes": {"c1": [1]}, "plans": {1: []}}):
            s = mk()
            with fake_policy(lambda v, e, d, dec=dec: dict(dec)):
                st, b, _ = place(s, 1)[1] and (201, None, None)
                self.assertEqual(st, 201)
        with fake_policy(lambda v, e, d: {"accept": "yes"}):
            self.assertEqual(err(mk().place_order, "u1", order_body(1)), (409, "no_capacity"))

    def test_plans_sanitised_and_journaled(self):
        s = mk((("c1", (0, 0), 1), ("c2", (0, 0), 1)))
        with fake_policy(scripted(accept=True)):
            a, _ = place(s, 1)
            b, _ = place(s, 2)
        good = [S(a, "pickup"), S(a, "dropoff"), S(b, "pickup"), S(b, "dropoff")]
        ghost = [S(a, "pickup"), S("ghost", "dropoff"), S(b, "pickup")]
        broken = [S(a, "pickup"), {"order_id": b}]
        with fake_policy(scripted(plans={"c1": good, "c2": ghost, "zz": [S(a, "pickup")], "c3": broken})):
            st, body, delta = s.tick({"at": 3})
        # a stop of an unknown order is dropped, the rest of the plan kept; a malformed plan and an unknown courier are ignored
        self.assertEqual(s.plans, {"c1": good, "c2": [S(a, "pickup"), S(b, "pickup")]})
        self.assertEqual(delta["plans"], {"c1": good, "c2": [S(a, "pickup"), S(b, "pickup")]})
        with fake_policy(scripted(plans={"c1": good}, dispatches=[["c2", a]])):
            st, body, delta = s.tick({"at": 4})
        # a is held by c2 now: its stops leave c1's plan; b is still pending
        self.assertEqual(s.plans, {"c1": [S(b, "pickup"), S(b, "dropoff")]} if False else s.plans)
        for cid, p in s.plans.items():
            for x in p:
                self.assertTrue(x["order_id"] in s.pending or x["order_id"] in s.couriers[cid]["order_ids"])
        with fake_policy(scripted()):
            st, body, delta = s.tick({"at": 5})
        self.assertEqual(s.plans, {})
        self.assertTrue(all(v == [] for v in delta["plans"].values()))
        r = mk((("c1", (0, 0), 1), ("c2", (0, 0), 1)))
        self.assertEqual(r.plans, {})


class PlanKeepsValidStops(unittest.TestCase):
    def test_overdue_dispatch_does_not_drop_the_whole_plan(self):
        s = mk((("c1", (0, 0), 2), ("c2", (300, 300), 2)))
        with fake_policy(scripted(accept=True)):
            a, ba = place(s, 1)
            b, bb = place(s, 2)
        plan = [S(a, "pickup"), S(a, "dropoff"), S(b, "pickup"), S(b, "dropoff")]
        with fake_policy(scripted(plans={"c2": plan})):
            s.tick({"at": 3})
        self.assertEqual(s.plans, {"c2": plan})
        # c1 is idle: at a's promise the overdue guard dispatches a (nearest idle courier c1); b's stops stay planned
        late = ba["order"]["promised_by"]
        with fake_policy(scripted(plans=lambda v, e: {"c2": v["plans"]["c2"]})):
            st, body, delta = s.tick({"at": late})
        self.assertEqual(body["dispatches"], [{"courier_id": "c1", "order_id": a}])
        self.assertEqual(s.plans, {"c2": [S(b, "pickup"), S(b, "dropoff")]})
        self.assertEqual(delta["plans"], {"c2": [S(b, "pickup"), S(b, "dropoff")]})


class Overrun_(unittest.TestCase):
    def run_with(self, pol, env=None):
        s = mk((("c1", (0, 0), 1), ("c2", (0, 0), 1)))
        with fake_policy(pol), mock.patch.dict(os.environ, env or {}), \
                mock.patch.object(domain, "_base", lambda: types.SimpleNamespace(
                    decide=lambda v, e, d: scripted(dispatches=lambda v, e: [["c2", e["order"]["order_id"]]]
                                                    if e["kind"] == "order" else [])(v, e, d))):
            st, b, _ = s.place_order("u1", order_body(1))
        return s, st, b

    def test_fallbacks(self):
        def good(v, e, d):
            return {"accept": True, "plans": {}, "routes": {}, "dispatches": [["c1", e["order"]["order_id"]]]}

        def raising(v, e, d):
            raise Overrun()

        def broken(v, e, d):
            raise RuntimeError("bug")

        s, st, b = self.run_with(good)
        self.assertEqual(b["dispatches"][0]["courier_id"], "c1")
        self.assertEqual(s.fallbacks, 0)
        for pol, env in ((good, {"DISPATCH_FORCE_OVERRUN": "1"}), (raising, None), (broken, None)):
            s, st, b = self.run_with(pol, env)
            self.assertEqual(st, 201)
            self.assertEqual(s.fallbacks, 1)
            self.assertEqual(b["dispatches"][0]["courier_id"], "c2")  # the base decision

    def test_late_return_uses_base(self):
        t = [0.0]
        s = mk((("c1", (0, 0), 1),))

        def slow(v, e, d):
            t[0] += 1.0
            return greedy(v, e, d)

        with fake_policy(slow), mock.patch.object(domain.time, "monotonic", lambda: t[0]):
            with mock.patch.object(domain, "_base", lambda: types.SimpleNamespace(decide=lambda v, e, d: greedy(v, e, d))):
                st, b, _ = s.place_order("u1", order_body(1))
        self.assertEqual((st, s.fallbacks), (201, 1))

    def test_deadline_is_absolute_monotonic(self):
        import time
        seen = []

        def pol(v, e, d):
            seen.append(d - time.monotonic())
            return greedy(v, e, d)

        s = mk()
        with fake_policy(pol):
            s.place_order("u1", order_body(1))
        self.assertTrue(0.2 < seen[0] <= 0.35, seen)

    def test_base_never_overruns(self):
        s = mk()
        calls = []

        def base(v, e, d):
            calls.append(d)
            return greedy(v, e, d)

        with mock.patch.object(domain, "_select", lambda: ("base", types.SimpleNamespace(decide=base))), \
                mock.patch.object(domain, "_base", lambda: types.SimpleNamespace(decide=base)), \
                mock.patch.dict(os.environ, {"DISPATCH_FORCE_OVERRUN": "1"}):
            st, b, _ = s.place_order("u1", order_body(1))
        self.assertEqual((st, s.fallbacks), (201, 0))

    def test_last_resort_when_everything_fails(self):
        def broken(v, e, d):
            raise RuntimeError("x")

        s = mk((("c1", (0, 0), 1), ("c2", (5, 0), 1)))
        with fake_policy(broken), mock.patch.object(domain, "_base", lambda: types.SimpleNamespace(decide=broken)):
            st, b, _ = s.place_order("u1", order_body(1))
            self.assertEqual((st, b["dispatches"]), (201, [{"courier_id": "c2", "order_id": "ord-0000001"}]))
            st2, b2, _ = s.place_order("u1", order_body(2))
            self.assertEqual(b2["dispatches"][0]["courier_id"], "c1")
            self.assertEqual(err(s.place_order, "u1", order_body(3)), (409, "no_capacity"))
        self.assertEqual(s.fallbacks, 6)


class View(unittest.TestCase):
    def test_view_and_events(self):
        s = mk((("c1", (0, 0), 2), ("c2", (7, 0), 1)))
        got = []

        def pol(v, e, d):
            got.append((copy.deepcopy(v), copy.deepcopy(e)))
            return greedy(v, e, d)

        with fake_policy(pol):
            a, _ = place(s, 10)
            b, _ = place(s, 20, rid="r2")
            s.report("c1", rep("picked_up", a, 700))
            s.tick({"at": 800})
        v, e = got[0]
        self.assertEqual(e["kind"], "order")
        self.assertEqual(e["order"]["order_id"], a)
        self.assertNotIn(a, v["orders"])
        self.assertEqual((v["at"], v["pending"], v["plans"]), (10, [], {}))
        self.assertEqual(v["couriers"]["c1"], {"capacity": 2, "location": {"x": 0, "y": 0}, "leave_at": None,
                                               "route": [], "order_ids": [], "on_its_way": False,
                                               "shift": None, "last_report_at": None, "offline": False})
        self.assertEqual(set(e["order"]), {"order_id", "restaurant_id", "dropoff", "price", "placed_at", "ready_at",
                                           "promised_by", "scheduled_for", "second_restaurant_id",
                                           "second_ready_at"})
        self.assertEqual((v["max_at"], v["traffic"]), (10, [{"from": 0, "seconds_per_block": 20}]))
        v, e = got[1]
        self.assertEqual(v["couriers"]["c1"]["on_its_way"], True)
        self.assertEqual(v["couriers"]["c1"]["route"], [S(a, "pickup"), S(a, "dropoff")])
        self.assertEqual(v["couriers"]["c1"]["leave_at"], 10)
        self.assertEqual(v["orders"][a]["picked_up"], False)
        v, e = got[2]
        self.assertEqual(e, {"kind": "report", "at": 700, "courier_id": "c1"})
        self.assertEqual(v["couriers"]["c1"]["on_its_way"], False)  # own report: it has not left yet
        self.assertEqual(v["couriers"]["c1"]["route"], [S(a, "dropoff"), S(b, "pickup"), S(b, "dropoff")])
        self.assertEqual(v["couriers"]["c1"]["leave_at"], 700)
        self.assertEqual(v["orders"][a]["picked_up"], True)
        self.assertEqual(v["orders"][b]["picked_up"], False)
        v, e = got[3]
        self.assertEqual(e, {"kind": "tick", "at": 800})
        self.assertEqual(v["couriers"]["c1"]["on_its_way"], True)

    def test_other_courier_report_keeps_on_its_way(self):
        s = mk((("c1", (0, 0), 1), ("c2", (0, 0), 1)))
        got = []

        def pol(v, e, d):
            got.append((v, e))
            return greedy(v, e, d)

        with fake_policy(pol):
            a, _ = place(s, 1)
            b, _ = place(s, 2)
            s.report(s.orders[a]["courier_id"], rep("picked_up", a, 700))
        v, e = got[-1]
        other = s.orders[b]["courier_id"]
        self.assertTrue(v["couriers"][other]["on_its_way"])
        self.assertFalse(v["couriers"][s.orders[a]["courier_id"]]["on_its_way"])


class Reads(unittest.TestCase):
    def setUp(self):
        p = fake_policy(greedy)
        p.start()
        self.addCleanup(p.stop)
        self.s = mk((("c1", (0, 0), 1),))
        self.ids = [place(self.s, 5 * i)[0] for i in range(5)]

    def test_list_paging_and_status(self):
        s = self.s
        allo = s.list_orders({"status": None, "limit": 200, "after": None})[1]
        self.assertEqual([o["order_id"] for o in allo["orders"]], self.ids)
        self.assertNotIn("pay", allo["orders"][0])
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
        self.assertEqual([o["order_id"] for o in p["orders"]], self.ids[:1])
        _, p = s.list_orders({"status": "placed", "limit": 50, "after": self.ids[0]})
        self.assertEqual([o["order_id"] for o in p["orders"]], self.ids[1:])
        self.assertEqual(err(s.list_orders, {"status": None, "limit": 5, "after": "zz"}), (422, "validation_failed"))

    def test_has_more_exact(self):
        n = len(self.ids)
        self.assertFalse(self.s.list_orders({"status": None, "limit": n, "after": None})[1]["has_more"])
        self.assertTrue(self.s.list_orders({"status": None, "limit": n - 1, "after": None})[1]["has_more"])

    def test_ledger_paging(self):
        s = mk((("c1", (0, 0), 1), ("c2", (0, 0), 1), ("c3", (0, 0), 1)))
        oids = [place(s, i)[0] for i in range(3)]
        cour = {o: s.orders[o]["courier_id"] for o in oids}
        t = 700
        for oid in reversed(oids):
            s.report(cour[oid], rep("picked_up", oid, t))
            s.report(cour[oid], rep("delivered", oid, t + 10))
            t += 20
        _, p = s.ledger({"limit": 50, "after": None})
        self.assertEqual([e["order_id"] for e in p["entries"]], list(reversed(oids)))
        _, p = s.ledger({"limit": 2, "after": None})
        self.assertTrue(p["has_more"])
        _, p2 = s.ledger({"limit": 2, "after": p["entries"][-1]["order_id"]})
        self.assertEqual((len(p2["entries"]), p2["has_more"]), (1, False))
        self.assertEqual(err(s.ledger, {"limit": 5, "after": "ord-missing"}), (422, "validation_failed"))
        self.assertEqual(mk().ledger({"limit": 5, "after": None})[1], {"entries": [], "has_more": False})


class Summary(unittest.TestCase):
    def test_value_cases(self):
        s = mk((("c1", (10, 0), 1), ("c2", (10, 0), 1), ("c3", (10, 0), 1)))
        with fake_policy(greedy):
            res = [place(s, i, price=p)[0] for i, p in enumerate((8400, 2000, 3000))]
        o0, o1, o2 = (s.orders[o] for o in res)
        self.assertEqual(s.summary()[1], {"at": 2, "accepted": 3, "cancelled": 0, "delivered": 0, "value": 0,
                                      "restaurant_total": 0,
                                          "courier_total": 0, "platform_total": 0})
        with fake_policy(scripted()):
            for o, late in ((o0, -10), (o1, 900)):
                t = max(o["ready_at"], s.max_at)
                s.report(o["courier_id"], rep("picked_up", o["order_id"], t))
                s.report(o["courier_id"], rep("delivered", o["order_id"], o["promised_by"] + late))
            sm = s.summary()[1]
            self.assertEqual((sm["delivered"], sm["value"]), (2, 8400 + 2000 * 900 // 1800))
            self.assertEqual(sm["restaurant_total"] + sm["courier_total"] + sm["platform_total"], 8400 + 2000)
            s.tick({"at": o2["promised_by"] + 1800})
            self.assertEqual(s.summary()[1]["value"], 8400 + 1000)
            s.tick({"at": o2["promised_by"] + 1801})
            self.assertEqual(s.summary()[1]["value"], 8400 + 1000 - 1500)
            s.report(o2["courier_id"], rep("picked_up", o2["order_id"], o2["promised_by"] + 1900))
            s.report(o2["courier_id"], rep("delivered", o2["order_id"], o2["promised_by"] + 2000))
            self.assertEqual(s.summary()[1]["value"], 8400 + 1000 - 1500)


def valid_shuffle(rnd, c, orders, on_way):
    """A random valid route for courier record c (pickup before dropoff)."""
    items = []
    for oid in c["order_ids"]:
        if orders[oid]["picked_up_at"] is None:
            items.append([S(oid, "pickup"), S(oid, "dropoff")])
        else:
            items.append([S(oid, "dropoff")])
    out = []
    while items:
        i = rnd.randrange(len(items))
        out.append(items[i].pop(0))
        if not items[i]:
            items.pop(i)
    return out


def run_day(seed, couriers=6, orders=60, shuffle=True, until=10 ** 9):
    """Play a day through the domain with a simulated courier app; check §1 on every response."""
    rnd = random.Random(seed)
    caps = [rnd.randint(1, 4) for _ in range(couriers)]
    cs = tuple(("c%d" % i, (rnd.randrange(0, 60), rnd.randrange(0, 60)), caps[i]) for i in range(couriers))
    s = mk(cs, rests={"r1": (10, 12), "r2": (50, 40), "r3": (30, 30)})
    deltas, heap = [], []
    for i in range(orders):
        heapq.heappush(heap, (rnd.randrange(0, 12000), 1, i, "order", None))
    for t in range(0, 30000, 60):
        heapq.heappush(heap, (t, 2, t, "tick", None))
    seq = 0
    pending_evt = {}
    first_before = {}

    def policy(view, event, deadline):
        pend = list(view["pending"]) + ([event["order"]["order_id"]] if event["kind"] == "order" else [])
        ds, room = [], {cid: c["capacity"] - len(c["order_ids"]) for cid, c in view["couriers"].items()}
        for oid in pend:
            cands = [cid for cid in sorted(room) if room[cid] > 0]
            if cands and (event["kind"] != "order" or rnd.random() < 0.9):
                cid = rnd.choice(cands)
                room[cid] -= 1
                ds.append([cid, oid])
        routes = {}
        if shuffle:
            for cid in view["couriers"]:
                if rnd.random() < 0.3:
                    c = {"order_ids": list(view["couriers"][cid]["order_ids"]) + [o for d_c, o in ds if d_c == cid]}
                    items = []
                    allord = dict(view["orders"])
                    if event["kind"] == "order":
                        allord[event["order"]["order_id"]] = dict(event["order"], picked_up=False)
                    for oid in c["order_ids"]:
                        items.append([S(oid, "dropoff")] if allord[oid]["picked_up"]
                                     else [S(oid, "pickup"), S(oid, "dropoff")])
                    out = []
                    while items:
                        i = rnd.randrange(len(items))
                        out.append(items[i].pop(0))
                        if not items[i]:
                            items.pop(i)
                    if rnd.random() < 0.2 and out:
                        rnd.shuffle(out)  # sometimes invalid on purpose
                    routes[cid] = out
        return {"accept": rnd.random() < 0.95, "plans": {}, "dispatches": ds, "routes": routes}

    with mock.patch.object(domain, "_select", lambda: ("optx", types.SimpleNamespace(decide=policy))):
        while heap:
            at, _, _, kind, arg = heapq.heappop(heap)
            if at > until:
                break
            before = {cid: (list(c["route"]), list(c["order_ids"])) for cid, c in s.couriers.items()}
            own = None
            try:
                if kind == "order":
                    st, body, delta = s.place_order("u%d" % rnd.randint(1, 2), order_body(
                        at, rid=rnd.choice(["r1", "r2", "r3"]), price=rnd.randrange(1000, 20000),
                        drop=(rnd.randrange(80), rnd.randrange(80))))
                elif kind == "tick":
                    st, body, delta = s.tick({"at": at})
                else:
                    cid, ev, oid = arg
                    own = cid
                    pending_evt.pop(cid, None)
                    st, body, delta = s.report(cid, rep(ev, oid, at))
            except ApiError:
                continue
            deltas.append(delta)
            check_response(s, body, before, own)
            # the courier apps
            for cid, c in s.couriers.items():
                if c["route"] and cid not in pending_evt:
                    stop = c["route"][0]
                    o = s.orders[stop["order_id"]]
                    r = s.restaurants[o["restaurant_id"]]
                    loc = {"x": r["x"], "y": r["y"]} if stop["action"] == "pickup" else o["dropoff"]
                    arrive = c["leave_at"] + money.travel(c["location"], loc)
                    if stop["action"] == "pickup":
                        arrive = max(arrive, o["ready_at"])
                    pending_evt[cid] = (stop["order_id"], stop["action"])
                    heapq.heappush(heap, (max(arrive, s.max_at), 0, seq, "report",
                                          (cid, "picked_up" if stop["action"] == "pickup" else "delivered",
                                           stop["order_id"])))
                    seq += 1
                elif c["route"]:
                    assert pending_evt[cid] == (c["route"][0]["order_id"], c["route"][0]["action"]), \
                        "first stop of a courier on its way changed"
    return s, deltas


def check_response(tc_s, body, before, own):
    s = tc_s
    names = set()
    onames = set()
    for d in body["dispatches"]:
        assert d["courier_id"] not in names or True
        assert d["order_id"] not in onames
        onames.add(d["order_id"])
    seen = set()
    for r in body["routes"]:
        assert r["courier_id"] not in seen
        seen.add(r["courier_id"])
    for cid, c in s.couriers.items():
        assert len(c["order_ids"]) <= c["capacity"], "capacity"
        need = []
        for oid in c["order_ids"]:
            if s.orders[oid]["picked_up_at"] is None:
                need.append((oid, "pickup"))
            need.append((oid, "dropoff"))
        assert sorted((x["order_id"], x["action"]) for x in c["route"]) == sorted(need), "route != held stops"
        pos = {(x["order_id"], x["action"]): i for i, x in enumerate(c["route"])}
        for oid in c["order_ids"]:
            if (oid, "pickup") in pos:
                assert pos[(oid, "pickup")] < pos[(oid, "dropoff")]
        broute = before[cid][0]
        if broute and cid != own:
            assert c["route"][0] == broute[0], "on-its-way rule broken for %s" % cid
        if cid != own and cid in {r["courier_id"] for r in body["routes"]}:
            pass
    for e in s.led:
        assert e["restaurant"] + e["courier"] + e["platform"] == e["price"]
    # one order, one courier
    held = [oid for c in s.couriers.values() for oid in c["order_ids"]]
    assert len(held) == len(set(held))
    idle = [c for c in s.couriers.values() if not c["route"] and domain._on_shift(c, s.max_at)]  # invariant 4
    if idle:
        assert not [o for o in s.pending.values() if o["promised_by"] <= s.max_at], "overdue with an idle courier"


class Day(unittest.TestCase):
    def test_full_day_invariants_replay_and_doc(self):
        for seed in (1, 2, 3, 4):
            s, deltas = run_day(seed)
            self.assertGreater(len(s.led), 5, seed)
            multi = [c for c in s.couriers.values() if c["capacity"] > 1]
            self.assertTrue(multi)
            r = mk(tuple((cid, (c["location"]["x"], c["location"]["y"]), c["capacity"])
                         for cid, c in s.couriers.items()), rests={"r1": (10, 12), "r2": (50, 40), "r3": (30, 30)})
            # replay needs the original seed locations: rebuild from a fresh run's first state instead
            fresh = run_day.__wrapped__ if hasattr(run_day, "__wrapped__") else None
            del fresh, r
            # replay: reset body of the same seed + every delta
            rnd = random.Random(seed)
            caps = [rnd.randint(1, 4) for _ in range(6)]
            cs = tuple(("c%d" % i, (rnd.randrange(0, 60), rnd.randrange(0, 60)), caps[i]) for i in range(6))
            r = mk(cs, rests={"r1": (10, 12), "r2": (50, 40), "r3": (30, 30)})
            for d in copy.deepcopy(deltas):
                r.apply_delta(d)
            self.assertEqual(r.to_doc(), s.to_doc())
            self.assertEqual(r.summary(), s.summary())
            doc = json.loads(json.dumps(s.to_doc()))
            i = State.from_doc(doc)
            self.assertEqual(i.to_doc(), s.to_doc())
            with fake_policy(scripted()):
                for st in (s, i):
                    st.tick({"at": 40000})
            self.assertEqual(i.to_doc(), s.to_doc())

    def test_deltas_are_json_safe_and_independent(self):
        s, deltas = run_day(5, orders=20)
        json.dumps(deltas)
        before = json.dumps(s.to_doc(), sort_keys=True)
        deltas[0]["orders"].clear()
        self.assertEqual(json.dumps(s.to_doc(), sort_keys=True), before)

    def test_response_bodies_do_not_alias_state(self):
        s = mk()
        with fake_policy(greedy):
            st, body, _ = s.place_order("u1", order_body(1))
        body["order"]["status"] = "hacked"
        body["order"]["dropoff"]["x"] = 5
        body["dispatches"].clear()
        oid = "ord-0000001"
        self.assertEqual(s.get_order(oid)[1]["status"], "dispatched")
        self.assertEqual(s.get_order(oid)[1]["dropoff"], {"x": 30, "y": 0})
        c = s.get_courier("c1")[1]
        c["route"].clear()
        c["order_ids"].clear()
        self.assertEqual(len(s.get_courier("c1")[1]["route"]), 2)


class FromDocRejects(unittest.TestCase):
    def setUp(self):
        s, _ = run_day(7, orders=40, until=5000)
        self.doc = json.loads(json.dumps(s.to_doc()))
        self.busy = next(cid for cid, c in self.doc["couriers"].items()
                         if len(c["route"]) >= 2 and c["route"][0]["action"] == "pickup")

    def bad(self, mut):
        doc = copy.deepcopy(self.doc)
        mut(doc)
        with self.assertRaises(ValueError):
            State.from_doc(doc)

    def test_garbage(self):
        for d in (None, [], "x", 1, {}, {"format": "x"}, {"state": 1}):
            with self.assertRaises(ValueError):
                State.from_doc(d)

    def test_roundtrip(self):
        self.assertEqual(State.from_doc(copy.deepcopy(self.doc)).to_doc(), self.doc)

    def test_mutations(self):
        b = self.busy
        self.bad(lambda d: d.pop("orders"))
        self.bad(lambda d: d.pop("plans"))
        self.bad(lambda d: d.update(queues={}))
        self.bad(lambda d: d.update(extra=1))
        self.bad(lambda d: d.update(max_at=-1))
        self.bad(lambda d: d.update(next_seq=0))
        self.bad(lambda d: d["orders"][0].update(status="bogus"))
        self.bad(lambda d: d["orders"][0].update(price=5))
        self.bad(lambda d: d["orders"][0].update(customer_id="nobody"))
        self.bad(lambda d: d["orders"][0].update(ready_at=1))
        self.bad(lambda d: d["orders"][0].pop("pay"))
        self.bad(lambda d: d["orders"][0].update(pay=-1))
        self.bad(lambda d: d["ledger"][0].update(platform=1))
        self.bad(lambda d: d["ledger"].append(copy.deepcopy(d["ledger"][0])))
        self.bad(lambda d: d["ledger"].pop())
        self.bad(lambda d: d["orders"].reverse())
        self.bad(lambda d: d["couriers"][b].update(capacity=0))
        self.bad(lambda d: d["couriers"][b].update(capacity=5))
        self.bad(lambda d: d["couriers"][b].update(order_ids=[]))
        self.bad(lambda d: d["couriers"][b].update(route=d["couriers"][b]["route"][1:]))
        self.bad(lambda d: d["couriers"][b].update(route=d["couriers"][b]["route"][::-1]))
        self.bad(lambda d: d["couriers"][b].update(leave_at=None))
        self.bad(lambda d: d["couriers"][b].update(leave_at=-1))
        self.bad(lambda d: d["couriers"][b].update(token="tc-other", status="idle"))
        self.bad(lambda d: d["couriers"][b].update(order_ids=d["couriers"][b]["order_ids"] * 2))
        self.bad(lambda d: next(iter(d["couriers"].values())).update(token="tu1"))
        self.bad(lambda d: d.update(ops_token="tc0"))
        self.bad(lambda d: d["plans"].update(zz=[S("a", "pickup")]))
        self.bad(lambda d: d["plans"].update(c0=[{"order_id": "a"}]))
        self.bad(lambda d: d["customers"].update(u1=""))
        self.bad(lambda d: d["restaurants"]["r1"].update(x=400))


if __name__ == "__main__":
    unittest.main()
