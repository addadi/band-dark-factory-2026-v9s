"""Stage-4 decision boundary unit tests.
Run: cd stage-4 && python3.12 -m unittest discover -s ../factory/stage-4/optimizer -p 'test_*.py'"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "..", "stage-4"))
from app import policy  # noqa: E402
from app.policy import base  # noqa: E402

R = {"r1": {"x": 0, "y": 0, "prep_seconds": 600}}


def courier(cap=1, x=0, y=0, route=(), held=(), leave=0, way=False):
    return {"capacity": cap, "location": {"x": x, "y": y}, "leave_at": leave, "route": list(route),
            "order_ids": list(held), "on_its_way": way}


def order(oid, at=0, price=1000, dx=10, picked=False):
    ready = at + 600
    return {"order_id": oid, "restaurant_id": "r1", "dropoff": {"x": dx, "y": 0}, "price": price,
            "placed_at": at, "ready_at": ready, "promised_by": ready + 20 * dx + 900, "picked_up": picked}


def P(o):
    return {"order_id": o, "action": "pickup"}


def D(o):
    return {"order_id": o, "action": "dropoff"}


def view(couriers, orders=None, pending=(), plans=None, at=0):
    return {"at": at, "restaurants": R, "couriers": couriers, "orders": orders or {}, "pending": list(pending),
            "plans": plans or {}}


class Base2Compat(unittest.TestCase):
    def test_selector(self):
        self.assertEqual(policy.current(), os.environ.get("DISPATCH_POLICY") or policy.POLICY)
        self.assertIs(policy.get("base"), base)

    def test_accept_dispatch_and_route(self):
        v = view({"c2": courier(), "c1": courier()})
        d = base.decide(v, {"kind": "order", "at": 0, "order": order("a")}, None)
        self.assertTrue(d["accept"])
        self.assertEqual(d["dispatches"], [["c1", "a"]])
        self.assertEqual(d["routes"], {"c1": [P("a"), D("a")]})

    def test_capacity_two_takes_second_order(self):
        o = order("a")
        v = view({"c1": courier(cap=2, route=[P("a"), D("a")], held=["a"], way=True)}, {"a": o},
                 plans={"c1": [P("a"), D("a")]})
        d = base.decide(v, {"kind": "order", "at": 0, "order": order("b")}, None)
        self.assertTrue(d["accept"])
        self.assertEqual(d["dispatches"], [["c1", "b"]])
        r = d["routes"]["c1"]
        self.assertEqual(r[0], P("a"))  # on its way: keeps its next stop
        self.assertEqual(sorted((s["order_id"], s["action"]) for s in r),
                         [("a", "dropoff"), ("a", "pickup"), ("b", "dropoff"), ("b", "pickup")])

    def test_refuse_far(self):
        v = view({"c1": courier(x=399, y=399)})
        d = base.decide(v, {"kind": "order", "at": 0, "order": order("a")}, None)
        self.assertFalse(d["accept"])
        self.assertEqual(d["dispatches"], [])

    def test_full_courier_plans_not_dispatches(self):
        o = order("a")
        v = view({"c1": courier(cap=1, route=[P("a"), D("a")], held=["a"], way=True)}, {"a": o},
                 plans={"c1": [P("a"), D("a")]})
        d = base.decide(v, {"kind": "order", "at": 0, "order": order("b", price=1000, dx=5)}, None)
        if d["accept"]:
            self.assertEqual(d["dispatches"], [])
            self.assertEqual(d["plans"]["c1"][:2], [P("a"), D("a")])


class OptD2(unittest.TestCase):
    def test_uncongested_equals_base(self):
        from app.policy import optd
        v = view({"c2": courier(), "c1": courier(cap=2)})
        ev = {"kind": "order", "at": 0, "order": order("a")}
        self.assertEqual(optd.decide(v, ev, None), base.decide(v, ev, None))


class OptC2(unittest.TestCase):
    def test_reporter_route_resequenced_and_valid(self):
        from app.policy import optd
        orders = {"a": order("a", dx=40), "b": order("b", dx=5)}
        route = [P("a"), P("b"), D("a"), D("b")]
        c = courier(cap=2, route=route, held=["a", "b"], way=False)
        v = view({"c1": c}, orders, plans={"c1": route})
        d = optd.decide(v, {"kind": "report", "at": 0, "courier_id": "c1"}, None)
        r = d["routes"].get("c1", route)
        self.assertEqual(sorted((s["order_id"], s["action"]) for s in r), sorted((s["order_id"], s["action"]) for s in route))
        self.assertLess([s["order_id"] + s["action"] for s in r].index("apickup"), [s["order_id"] + s["action"] for s in r].index("adropoff"))
        self.assertEqual(r[2:], [D("b"), D("a")])  # nearer drop-off first


class Base3(unittest.TestCase):
    TRAFFIC = [{"from": 0, "seconds_per_block": 20}, {"from": 1000, "seconds_per_block": 40}]

    def test_rate_at_departure(self):
        base.use_traffic(self.TRAFFIC)
        self.assertEqual(base.rate(999), 20)
        self.assertEqual(base.rate(1000), 40)
        o = order("a", dx=10)
        st = base.step((990, {"x": 0, "y": 0}, 1, 0), D("a"), {"a": o}, R, (2, None))
        self.assertEqual(st[0], 990 + 20 * 10)  # whole trip at the rate when it starts
        st = base.step((1000, {"x": 0, "y": 0}, 1, 0), D("a"), {"a": o}, R, (2, None))
        self.assertEqual(st[0], 1000 + 40 * 10)
        base.use_traffic(None)

    def test_off_shift_not_dispatched_but_planned(self):
        c = courier()
        c["shift"] = {"start": 5000, "end": 9000}
        v = view({"c1": c})
        d = base.decide(v, {"kind": "order", "at": 4000, "order": order("a", at=4000)}, None)
        self.assertEqual(d["dispatches"], [])
        if d["accept"]:
            self.assertEqual(d["plans"]["c1"], [P("a"), D("a")])

    def test_pickup_at_or_after_shift_end_impossible(self):
        c = courier()
        c["shift"] = {"start": 0, "end": 100}
        v = view({"c1": c}, at=100)
        d = base.decide(v, {"kind": "order", "at": 100, "order": order("a", at=100)}, None)
        self.assertFalse(d["accept"])

    def test_scheduled_not_dispatched_early(self):
        o = order("a")
        o["ready_at"] = 5000
        o["promised_by"] = 5000 + 20 * 10 + 900
        v = view({"c1": courier()})
        d = base.decide(v, {"kind": "order", "at": 0, "order": o}, None)
        self.assertTrue(d["accept"])
        self.assertEqual(d["dispatches"], [])
        v = view({"c1": courier()}, {"a": dict(o, picked_up=False)}, pending=["a"], plans=d["plans"], at=3200)
        d2 = base.decide(v, {"kind": "tick", "at": 3200}, None)
        self.assertEqual(d2["dispatches"], [["c1", "a"]])

    def test_late_reporter_leaves_at_max_at(self):
        o = order("a", dx=10)
        c = courier(route=[D("a")], held=["a"], way=False)
        orders = {"a": dict(o, picked_up=True)}
        v = view({"c1": c}, orders, plans={"c1": [D("a")]}, at=100)
        v["max_at"] = 700
        t, _, _, _ = base.start_state(c, base.now(v), orders)
        self.assertEqual(t, 700)


class Deadline4(unittest.TestCase):
    def test_deadline_raises_overrun(self):
        v = view({"c1": courier(), "c2": courier()})
        with self.assertRaises(TimeoutError):
            base.best_insertion(v, order("a"), {"a": order("a")}, {}, deadline=0.0)


class OptD3(unittest.TestCase):
    def test_scheduled_order_not_charged_for_waiting(self):
        from app.policy import optd
        o = order("a")
        o["ready_at"] = 20000
        o["promised_by"] = 20000 + 20 * 10 + 900
        busy = {"c%d" % k: courier(x=399, y=399) for k in range(2, 4)}
        busy["c1"] = courier()
        v = view(busy)
        d = optd.decide(v, {"kind": "order", "at": 0, "order": o}, None)
        self.assertTrue(d["accept"])
        self.assertEqual(d["dispatches"], [])

    def test_wait_tracked(self):
        from app.policy import optd
        o = order("a")
        o["ready_at"] = 5000
        st = base.wstep((0, {"x": 0, "y": 0}, 0, 0, 0), P("a"), {"a": o}, R, (1, None))
        self.assertEqual(st[0], 5000)
        self.assertEqual(st[4], 5000)


def SP(o):
    return {"order_id": o, "action": "second_pickup"}


R["r2"] = {"x": 5, "y": 0, "prep_seconds": 300}


def order2(oid, at=0, price=3000, dx=10):
    o = order(oid, at=at, price=price, dx=dx)
    o.update(second_restaurant_id="r2", second_ready_at=at + 300)
    o["promised_by"] = 600 + 20 * 5 + 20 * abs(dx - 5) + 900
    return o


class Base4(unittest.TestCase):
    def test_two_restaurant_insert_and_dispatch(self):
        v = view({"c1": courier(cap=1)})
        d = base.decide(v, {"kind": "order", "at": 0, "order": order2("a")}, None)
        self.assertTrue(d["accept"])
        self.assertEqual(d["dispatches"], [["c1", "a"]])
        r = d["routes"]["c1"]
        self.assertEqual(sorted(s["action"] for s in r), ["dropoff", "pickup", "second_pickup"])
        self.assertEqual(r[-1], D("a"))

    def test_two_restaurant_capacity_one_counts_one(self):
        o = order2("a")
        st = base.simulate((0, {"x": 0, "y": 0}, 0, 0), [P("a"), SP("a"), D("a")], {"a": o}, R, (1, None))
        self.assertIsNotNone(st)
        self.assertEqual(st[2], 0)

    def test_offline_courier_gets_nothing_and_plan_reinserted(self):
        oa = order("a")
        c1 = courier()
        c1["offline"] = True
        v = view({"c1": c1, "c2": courier()}, {"a": dict(oa)}, pending=["a"], plans={"c1": [P("a"), D("a")]})
        d = base.decide(v, {"kind": "report", "event": "offline", "at": 0, "courier_id": "c1"}, None)
        self.assertEqual(d["dispatches"], [["c2", "a"]])
        self.assertNotIn("c1", d["plans"])

    def test_cancelled_leaves_plan(self):
        v = view({"c1": courier(cap=1, route=[P("b"), D("b")], held=["b"], way=True)},
                 {"b": order("b")}, pending=[], plans={"c1": [P("b"), D("b"), P("a"), D("a")]})
        d = base.decide(v, {"kind": "cancel", "at": 0, "order_id": "a"}, None)
        self.assertEqual(d["plans"]["c1"], [P("b"), D("b")])

    def test_overdue_goes_to_lowest_idle_working_courier(self):
        o = order("a")
        o["promised_by"] = 10
        c1 = courier(x=0)
        c1["offline"] = True
        c2 = courier(x=399, y=399)
        c2["shift"] = {"start": 0, "end": 5}
        v = view({"c1": c1, "c2": c2, "c3": courier(x=399, y=399), "c4": courier()}, {"a": o}, pending=["a"], at=100)
        d = base.decide(v, {"kind": "tick", "at": 100}, None)
        self.assertEqual(d["dispatches"], [["c3", "a"]])

    def test_undo_fixed_first_stop(self):
        o = dict(order("a"), picked_up=False)
        c = courier(route=[P("a"), D("a")], held=["a"], way=False, leave=50)
        c["must_start"] = P("a")
        t, loc, n, fixed = base.start_state(c, 60, {"a": o})
        self.assertTrue(fixed)
        self.assertEqual(t, 50)

    def test_optd_offline_and_two_restaurants(self):
        from app.policy import optd
        v = view({"c1": courier(cap=2), "c2": courier(cap=2)})
        d = optd.decide(v, {"kind": "order", "at": 0, "order": order2("a")}, None)
        self.assertTrue(d["accept"])
        self.assertEqual(d["dispatches"], [["c1", "a"]])


if __name__ == "__main__":
    unittest.main()
