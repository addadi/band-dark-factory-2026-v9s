"""eta.py: the spec's rules over small hand-worked routes (rates, waiting for ready_at, unreported-stop floor)."""
import unittest

from app import eta


class S:
    pass


def state(couriers, orders, max_at=0, traffic=None):
    s = S()
    s.restaurants = {"r1": {"x": 0, "y": 0, "prep_seconds": 100}, "r2": {"x": 10, "y": 0, "prep_seconds": 100}}
    s.couriers = couriers
    s.orders = orders
    s.max_at = max_at
    s.traffic = traffic or [{"from": 0, "seconds_per_block": 20}]
    return s


def order(oid, rest="r1", drop=(0, 5), ready=0):
    return {"order_id": oid, "restaurant_id": rest, "dropoff": {"x": drop[0], "y": drop[1]}, "ready_at": ready}


def courier(loc, route, leave_at, cid="c1"):
    return {"courier_id": cid, "location": {"x": loc[0], "y": loc[1]}, "route": [
        {"order_id": o, "action": a} for o, a in route], "leave_at": leave_at}


class Eta(unittest.TestCase):
    def test_single_order_default_rate(self):
        # leave (0,0) at 100 for r1 (0 blocks), ready 150 -> wait; drop 5 blocks away: 150 + 100
        s = state({"c1": courier((0, 0), [("o1", "pickup"), ("o1", "dropoff")], 100)}, {"o1": order("o1", ready=150)})
        self.assertEqual(eta.etas(s), {"o1": 250})

    def test_two_orders_in_turn(self):
        s = state({"c1": courier((0, 0), [("o1", "pickup"), ("o2", "pickup"), ("o2", "dropoff"), ("o1", "dropoff")], 0)},
                  {"o1": order("o1", ready=0, drop=(0, 3)), "o2": order("o2", rest="r2", ready=0, drop=(10, 4))})
        # r1 at 0; r2 at 200 (10 blocks); o2 dropoff +4*20 = 280; o1 dropoff (10,4)->(0,3): 11 blocks = 220 -> 500
        self.assertEqual(eta.etas(s), {"o2": 280, "o1": 500})

    def test_rate_at_departure_applies_to_whole_trip(self):
        tr = [{"from": 0, "seconds_per_block": 20}, {"from": 100, "seconds_per_block": 50}]
        s = state({"c1": courier((0, 0), [("o1", "pickup"), ("o1", "dropoff")], 99)}, {"o1": order("o1", drop=(0, 10))},
                  traffic=tr)
        # pickup: 0 blocks at t=99; leaves at 99 (rate 20 until it leaves) -> 10 blocks * 20 = 299
        self.assertEqual(eta.etas(s), {"o1": 299})
        s = state({"c1": courier((0, 0), [("o1", "pickup"), ("o1", "dropoff")], 100)}, {"o1": order("o1", drop=(0, 10))},
                  traffic=tr)
        self.assertEqual(eta.etas(s), {"o1": 600})  # leaves at 100: 50 s/block

    def test_unreported_stop_not_before_max_at(self):
        s = state({"c1": courier((0, 0), [("o1", "dropoff")], 0)}, {"o1": order("o1", drop=(0, 1))}, max_at=500)
        self.assertEqual(eta.etas(s), {"o1": 500})
        s = state({"c1": courier((0, 0), [("o1", "dropoff")], 0)}, {"o1": order("o1", drop=(0, 40))}, max_at=500)
        self.assertEqual(eta.etas(s), {"o1": 800})

    def test_floor_applies_to_every_stop_and_shifts_later_ones(self):
        s = state({"c1": courier((0, 0), [("o1", "pickup"), ("o1", "dropoff")], 0)}, {"o1": order("o1", drop=(0, 1))},
                  max_at=1000)
        self.assertEqual(eta.etas(s), {"o1": 1020})  # pickup made at 1000 (floor), then 20 s

    def test_two_restaurant_order_waits_at_both_pickups(self):
        o = order("o1", rest="r1", ready=100, drop=(10, 5))
        o["second_restaurant_id"], o["second_ready_at"] = "r2", 900
        # leave (0,0) at 0: r1 at 0 blocks -> wait for 100; r2 is 10 blocks = 200 -> 300, wait for 900; dropoff 5 blocks = 100 -> 1000
        s = state({"c1": courier((0, 0), [("o1", "pickup"), ("o1", "second_pickup"), ("o1", "dropoff")], 0)}, {"o1": o})
        self.assertEqual(eta.etas(s), {"o1": 1000})
        # the other order of pickups: r2 first (200 -> wait 900), r1 10 blocks = 200 -> 1100, drop (10,5) from r1 = 15 blocks = 300 -> 1400
        s = state({"c1": courier((0, 0), [("o1", "second_pickup"), ("o1", "pickup"), ("o1", "dropoff")], 0)}, {"o1": o})
        self.assertEqual(eta.etas(s), {"o1": 1400})

    def test_second_pickup_already_made_is_not_in_the_route(self):
        o = order("o1", rest="r1", ready=100, drop=(0, 3))
        o["second_restaurant_id"], o["second_ready_at"] = "r2", 0
        s = state({"c1": courier((10, 0), [("o1", "pickup"), ("o1", "dropoff")], 50)}, {"o1": o})
        # at r2 (10,0) at 50: r1 is 10 blocks = 200 -> 250; drop 3 blocks = 60 -> 310
        self.assertEqual(eta.etas(s), {"o1": 310})

    def test_after_an_undo_the_walk_starts_at_the_undo_time_from_the_old_place(self):
        # the state already holds location = pre-report place and leave_at = the undo's at
        s = state({"c1": courier((0, 0), [("o1", "dropoff")], 700)}, {"o1": order("o1", drop=(0, 10))}, max_at=700)
        self.assertEqual(eta.etas(s), {"o1": 900})

    def test_empty_route_and_selection(self):
        s = state({"c1": courier((0, 0), [], None), "c2": courier((0, 0), [("o1", "dropoff")], 0, "c2")},
                  {"o1": order("o1", drop=(0, 2))})
        self.assertEqual(eta.etas(s), {"o1": 40})
        self.assertEqual(eta.etas(s, ["c1"]), {})
        self.assertEqual(eta.etas(s, ["c2"]), {"o1": 40})


if __name__ == "__main__":
    unittest.main()
