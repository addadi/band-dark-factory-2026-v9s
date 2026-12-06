"""Stage-2 decision boundary unit tests.
Run: cd stage-2 && python3.12 -m unittest discover -s ../factory/stage-2/optimizer -p 'test_*.py'"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "..", "stage-2"))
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


class Base2(unittest.TestCase):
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


if __name__ == "__main__":
    unittest.main()
