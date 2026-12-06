"""Unit tests for the decision boundary. Run: cd stage-1 && python3.12 -m unittest discover -s ../factory/stage-1/optimizer -p 'test_*.py'"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "..", "stage-1"))
from app import policy  # noqa: E402
from app.policy import base  # noqa: E402

R = {"r1": {"x": 0, "y": 0, "prep_seconds": 600}}


def courier(status="idle", x=0, y=0, at=0, oid=None):
    return {"status": status, "location": {"x": x, "y": y}, "order_id": oid,
            "free_at": at, "free_location": {"x": x, "y": y}}


def order(oid, at=0, price=1000, dx=10):
    ready = at + 600
    return {"order_id": oid, "restaurant_id": "r1", "dropoff": {"x": dx, "y": 0}, "price": price,
            "placed_at": at, "ready_at": ready, "promised_by": ready + 20 * dx + 900}


class Base(unittest.TestCase):
    def test_selector_default_and_env(self):
        self.assertEqual(policy.POLICY, "base")
        os.environ["DISPATCH_POLICY"] = "base"
        self.assertIs(policy.get(), base)
        del os.environ["DISPATCH_POLICY"]

    def test_accept_and_dispatch_lowest_courier(self):
        view = {"at": 0, "restaurants": R, "couriers": {"c2": courier(), "c1": courier()},
                "pending": {}, "queues": {}}
        d = base.decide(view, {"kind": "order", "at": 0, "order": order("o1")}, None)
        self.assertTrue(d["accept"])
        self.assertEqual(d["dispatches"], [["c1", "o1"]])

    def test_refuse_when_no_courier_can_make_it(self):
        view = {"at": 0, "restaurants": R, "couriers": {"c1": courier(x=399, y=399)},
                "pending": {}, "queues": {}}
        d = base.decide(view, {"kind": "order", "at": 0, "order": order("o1")}, None)
        self.assertFalse(d["accept"])
        self.assertEqual(d["dispatches"], [])

    def test_queue_behind_busy_courier(self):
        view = {"at": 0, "restaurants": R, "couriers": {"c1": courier("to_dropoff", at=300, oid="ox")},
                "pending": {}, "queues": {}}
        d = base.decide(view, {"kind": "order", "at": 0, "order": order("o1")}, None)
        self.assertTrue(d["accept"])
        self.assertEqual(d["queues"], {"c1": ["o1"]})
        self.assertEqual(d["dispatches"], [])

    def test_value(self):
        self.assertEqual(base.order_value(1800, 0), 1800)
        self.assertEqual(base.order_value(1800, 900), 900)
        self.assertEqual(base.order_value(1801, 1801), -900)


if __name__ == "__main__":
    unittest.main()
