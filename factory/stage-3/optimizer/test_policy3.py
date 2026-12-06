"""Stage-3 decision boundary unit tests.
Run: cd stage-3 && python3.12 -m unittest discover -s ../factory/stage-3/optimizer -p 'test_*.py'"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "..", "stage-3"))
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


class OptB2(unittest.TestCase):
    def test_uncongested_equals_base(self):
        from app.policy import optb
        v = view({"c2": courier(), "c1": courier(cap=2)})
        ev = {"kind": "order", "at": 0, "order": order("a")}
        self.assertEqual(optb.decide(v, ev, None), base.decide(v, ev, None))


class OptC2(unittest.TestCase):
    def test_reporter_route_resequenced_and_valid(self):
        from app.policy import optc
        orders = {"a": order("a", dx=40), "b": order("b", dx=5)}
        route = [P("a"), P("b"), D("a"), D("b")]
        c = courier(cap=2, route=route, held=["a", "b"], way=False)
        v = view({"c1": c}, orders, plans={"c1": route})
        d = optc.decide(v, {"kind": "report", "at": 0, "courier_id": "c1"}, None)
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


class OptB3(unittest.TestCase):
    def test_deadline_raises_overrun(self):
        from app.policy import optb
        v = view({"c1": courier(), "c2": courier()})
        with self.assertRaises(policy.Overrun):
            optb.best_insertion(v, order("a"), {"a": order("a")}, {}, deadline=0.0)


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
        st = optd.wstep((0, {"x": 0, "y": 0}, 0, 0, 0), P("a"), {"a": o}, R, (1, None))
        self.assertEqual(st[0], 5000)
        self.assertEqual(st[4], 5000)


if __name__ == "__main__":
    unittest.main()
