"""Stage 3 (Builder B): traffic, shifts, scheduled orders, late reports, guards on shift, doc v3."""
import copy
import unittest

from app import domain, traffic, validate
from app.domain import ApiError, State

from tests.test_domain import (S, err, fake_policy, greedy, mk, order_body, place, rep, scripted)

T3 = [{"from": 0, "seconds_per_block": 20}, {"from": 1000, "seconds_per_block": 40},
      {"from": 2000, "seconds_per_block": 10}]


def vfail(fn, *a):
    with unittest.TestCase().assertRaises(ApiError) as cm:
        fn(*a)
    return cm.exception.status, cm.exception.code


def reset_body(**extra):
    b = {"restaurants": [{"restaurant_id": "r1", "location": {"x": 1, "y": 1}, "prep_seconds": 60}],
         "couriers": [{"courier_id": "c1", "location": {"x": 0, "y": 0}, "token": "tc"}],
         "customers": [{"customer_id": "u1", "token": "tu"}], "ops_token": "ops"}
    b.update(extra)
    return b


class Rate(unittest.TestCase):
    def test_rate_boundaries(self):
        for t, want in ((0, 20), (999, 20), (1000, 40), (1999, 40), (2000, 10), (10 ** 6, 10)):
            self.assertEqual(traffic.rate(T3, t), want, t)

    def test_travel_uses_departure_rate(self):
        a, b = {"x": 0, "y": 0}, {"x": 3, "y": 4}
        self.assertEqual(traffic.travel(a, b, 999, T3), 140)
        self.assertEqual(traffic.travel(a, b, 1000, T3), 280)
        self.assertEqual(traffic.travel(a, b, 2000, T3), 70)
        self.assertEqual(traffic.travel(a, a, 1000, T3), 0)
        self.assertEqual(traffic.travel(a, b, 5, traffic.default_table()), 140)


class ValidateTraffic(unittest.TestCase):
    def check(self, table, ok):
        if ok:
            self.assertEqual(validate.reset(reset_body(traffic=table))["traffic"], table)
        else:
            self.assertEqual(vfail(validate.reset, reset_body(traffic=table)), (422, "validation_failed"), table)

    def test_cells(self):
        e = lambda f, s: {"from": f, "seconds_per_block": s}
        self.check([e(0, 20)], True)
        self.check([e(0, 5)], True)
        self.check([e(0, 120)], True)
        self.check([e(0, 4)], False)
        self.check([e(0, 121)], False)
        self.check([e(0, 20.0)], False)
        self.check([e(0, True)], False)
        self.check([e(0, "20")], False)
        self.check([e(0, None)], False)
        self.check([], False)
        self.check({"from": 0, "seconds_per_block": 20}, False)
        self.check(None, False)
        self.check([e(1, 20)], False)          # first from must be 0
        self.check([e(0, 20), e(0, 30)], False)  # strictly rising
        self.check([e(0, 20), e(500, 30), e(500, 40)], False)
        self.check([e(0, 20), e(500, 30), e(400, 40)], False)
        self.check([e(0, 20), e(500, 30), e(501, 40)], True)
        self.check([e(0, 20), e(-1, 30)], False)
        self.check([e(0.0, 20)], False)
        self.check([{"from": 0}], False)
        self.check([{"seconds_per_block": 20}], False)
        self.check([dict(e(0, 20), extra=1)], False)
        self.check([5], False)

    def test_default(self):
        self.assertEqual(validate.reset(reset_body())["traffic"], [{"from": 0, "seconds_per_block": 20}])
        self.assertEqual(State.from_reset(validate.reset(reset_body())).traffic,
                         [{"from": 0, "seconds_per_block": 20}])


class ValidateShift(unittest.TestCase):
    def shift(self, v):
        b = reset_body()
        b["couriers"][0]["shift"] = v
        return validate.reset(b)["couriers"][0]["shift"]

    def test_cells(self):
        self.assertEqual(self.shift({"start": 0, "end": 1}), {"start": 0, "end": 1})
        self.assertEqual(self.shift({"start": 3600, "end": 28800}), {"start": 3600, "end": 28800})
        for bad in ({"start": 5, "end": 5}, {"start": 6, "end": 5}, {"start": -1, "end": 5}, {"start": 0},
                    {"end": 5}, {"start": 0, "end": 5, "x": 1}, {"start": 0.0, "end": 5}, {"start": "0", "end": 5},
                    {"start": 0, "end": True}, {"start": True, "end": 5}, None, [], 5, {"start": 0, "end": None}):
            with self.assertRaises(ApiError, msg=repr(bad)):
                self.shift(bad)

    def test_none_without_shift(self):
        self.assertIsNone(validate.reset(reset_body())["couriers"][0]["shift"])
        s = State.from_reset(validate.reset(reset_body()))
        self.assertIsNone(s.get_courier("c1")[1]["shift"])

    def test_public_record(self):
        s = mk((("c1", (0, 0), 1), ("c2", (0, 0), 1)), shifts={"c1": {"start": 3600, "end": 28800}})
        self.assertEqual(s.get_courier("c1")[1]["shift"], {"start": 3600, "end": 28800})
        self.assertIsNone(s.get_courier("c2")[1]["shift"])
        self.assertEqual([c["shift"] for c in s.list_couriers()[1]["couriers"]],
                         [{"start": 3600, "end": 28800}, None])


class ValidateScheduled(unittest.TestCase):
    def body(self, **kw):
        b = {"restaurant_id": "r1", "dropoff": {"x": 1, "y": 1}, "price": 5000, "at": 100}
        b.update(kw)
        return b

    def test_cells(self):
        rests = {"r1": {"prep_seconds": 600}}
        self.assertEqual(validate.order(self.body(scheduled_for=700), rests)["scheduled_for"], 700)
        self.assertEqual(validate.order(self.body(scheduled_for=10 ** 6), rests)["scheduled_for"], 10 ** 6)
        self.assertIsNone(validate.order(self.body(), rests)["scheduled_for"])
        for bad in (699, 0, -5, 700.0, "700", True, None, [700], {}):
            with self.assertRaises(ApiError, msg=repr(bad)) as cm:
                validate.order(self.body(scheduled_for=bad), rests)
            self.assertEqual((cm.exception.status, cm.exception.code), (422, "validation_failed"))

    def test_prep_zero(self):
        rests = {"r1": {"prep_seconds": 0}}
        self.assertEqual(validate.order(self.body(scheduled_for=100), rests)["scheduled_for"], 100)
        with self.assertRaises(ApiError):
            validate.order(self.body(scheduled_for=99), rests)


class PromisedBy(unittest.TestCase):
    def test_promised_uses_rate_at_ready(self):
        s = mk(traffic=T3)
        with fake_policy(greedy):
            # placed 300 + prep 600 -> ready 900 (rate 20); 30 blocks r1(10,0)->(30,0) is 20 blocks
            _, b = place(s, 300)
            o = b["order"]
            self.assertEqual((o["ready_at"], o["promised_by"]), (900, 900 + 20 * 20 + 900))
            # ready 1100 -> rate 40
            _, b = place(s, 500)
            o = b["order"]
            self.assertEqual((o["ready_at"], o["promised_by"]), (1100, 1100 + 20 * 40 + 900))
            # ready 2600 -> rate 10
            _, b = place(s, 2000)
            o = b["order"]
            self.assertEqual((o["ready_at"], o["promised_by"]), (2600, 2600 + 20 * 10 + 900))

    def test_rate_boundary_on_ready(self):
        s = mk(traffic=T3)
        with fake_policy(greedy):
            _, b = place(s, 400)  # ready 1000 -> the new rate applies from 1000
        self.assertEqual(b["order"]["promised_by"], 1000 + 20 * 40 + 900)

    def test_scheduled(self):
        s = mk(traffic=T3)
        with fake_policy(greedy):
            _, b = place(s, 100, scheduled_for=1950)
        o = b["order"]
        self.assertEqual((o["scheduled_for"], o["ready_at"], o["promised_by"], o["placed_at"]),
                         (1950, 1950, 1950 + 20 * 40 + 900, 100))
        with fake_policy(greedy):
            _, b = place(s, 100, scheduled_for=2000)
        self.assertEqual(b["order"]["promised_by"], 2000 + 20 * 10 + 900)

    def test_scheduled_exact_minimum(self):
        s = mk()
        with fake_policy(greedy):
            _, b = place(s, 100, scheduled_for=700)
        self.assertEqual((b["order"]["ready_at"], b["order"]["scheduled_for"]), (700, 700))

    def test_scheduled_in_view_event(self):
        s = mk()
        got = []

        def pol(v, e, d):
            got.append((v, e))
            return greedy(v, e, d)

        with fake_policy(pol):
            place(s, 100, scheduled_for=900)
        self.assertEqual(got[0][1]["order"]["scheduled_for"], 900)
        self.assertEqual(got[0][1]["order"]["ready_at"], 900)

    def test_scheduled_refused_changes_nothing(self):
        s = mk()
        before = s.to_doc()
        with fake_policy(scripted(accept=False)):
            self.assertEqual(err(s.place_order, "u1", order_body(100, scheduled_for=900)), (409, "no_capacity"))
        self.assertEqual(s.to_doc(), before)

    def test_courier_share_still_counts_blocks(self):
        s = mk(traffic=[{"from": 0, "seconds_per_block": 120}])
        with fake_policy(greedy):
            a, _ = place(s, 0)
            s.report("c1", rep("picked_up", a, 5000))
            s.report("c1", rep("delivered", a, 9000))
        e = s.ledger({"limit": 10})[1]["entries"][0]
        self.assertEqual(e["courier"], 600 + 10 * 20)  # 20 blocks pickup->dropoff, whatever the rate


class Shifts(unittest.TestCase):
    def test_dispatch_guard_cells(self):
        # (shift, at, dispatched?)
        for shift, at, ok in (({"start": 1000, "end": 2000}, 999, False), ({"start": 1000, "end": 2000}, 1000, True),
                              ({"start": 1000, "end": 2000}, 1999, True), ({"start": 1000, "end": 2000}, 2000, False),
                              ({"start": 1000, "end": 2000}, 5000, False), (None, 5000, True), (None, 0, True)):
            s = mk(shifts={"c1": shift} if shift else None)
            with fake_policy(greedy):
                oid, b = place(s, at)
            self.assertEqual(bool(b["dispatches"]), ok, (shift, at))
            self.assertEqual(s.orders[oid]["status"], "dispatched" if ok else "placed", (shift, at))

    def test_courier_keeps_orders_after_shift(self):
        s = mk(shifts={"c1": {"start": 0, "end": 2000}})
        with fake_policy(greedy):
            a, _ = place(s, 100)
            self.assertEqual(s.orders[a]["status"], "dispatched")
            s.report("c1", rep("picked_up", a, 2500))
            st, b, _ = s.report("c1", rep("delivered", a, 3000))
        self.assertEqual(st, 200)
        self.assertEqual(s.orders[a]["status"], "delivered")

    def test_off_shift_gets_no_new_dispatch_after_report(self):
        s = mk(shifts={"c1": {"start": 0, "end": 2000}})
        with fake_policy(greedy):
            a, _ = place(s, 100)
            b, _ = place(s, 1900)  # capacity 1: pending
            self.assertEqual(s.orders[b]["status"], "placed")
            st, body, _ = s.report("c1", rep("picked_up", a, 2100))
            self.assertEqual(body["dispatches"], [])
            st, body, _ = s.report("c1", rep("delivered", a, 2500))
            self.assertEqual(body["dispatches"], [])
        self.assertEqual(s.orders[b]["status"], "placed")

    def test_guard_refuses_off_shift_courier_the_policy_named(self):
        s = mk((("c1", (0, 0), 1), ("c2", (0, 0), 1)), shifts={"c1": {"start": 5000, "end": 9000}})
        with fake_policy(greedy):  # greedy names c1 first, off shift at 100
            a, body = place(s, 100)
        self.assertEqual(body["dispatches"], [])
        self.assertEqual(s.orders[a]["status"], "placed")
        with fake_policy(scripted(dispatches=[["c2", a]])):
            st, b, _ = s.tick({"at": 200})
        self.assertEqual(b["dispatches"], [{"courier_id": "c2", "order_id": a}])

    def test_overdue_guard_only_on_shift_idle(self):
        s = mk((("c1", (0, 0), 1), ("c2", (40, 0), 1), ("c3", (0, 0), 1)),
               shifts={"c1": {"start": 5000, "end": 9000}, "c3": {"start": 0, "end": 500}})
        with fake_policy(scripted(dispatches=[])):  # policy never dispatches
            a, _ = place(s, 0)
            self.assertEqual(s.orders[a]["status"], "placed")
            pb = s.orders[a]["promised_by"]
            st, b, _ = s.tick({"at": pb})  # c1 not yet, c3 ended, c2 is the only idle on-shift courier
        self.assertEqual(b["dispatches"], [{"courier_id": "c2", "order_id": a}])
        self.assertEqual(s.orders[a]["courier_id"], "c2")

    def test_overdue_guard_nearest_by_traffic_and_id(self):
        s = mk((("c3", (10, 0), 1), ("c1", (10, 0), 1), ("c2", (0, 0), 1)), traffic=T3)
        with fake_policy(scripted(dispatches=[])):
            a, _ = place(s, 0)
            st, b, _ = s.tick({"at": s.orders[a]["promised_by"]})
        self.assertEqual(b["dispatches"], [{"courier_id": "c1", "order_id": a}])  # at distance 0, lowest id

    def test_overdue_guard_nobody_on_shift(self):
        s = mk(shifts={"c1": {"start": 9000, "end": 9500}})
        with fake_policy(scripted(dispatches=[])):
            a, _ = place(s, 0)
            st, b, _ = s.tick({"at": s.orders[a]["promised_by"] + 10})
        self.assertEqual(b["dispatches"], [])
        self.assertEqual(s.orders[a]["status"], "placed")


class DocV3(unittest.TestCase):
    def build(self):
        s = mk((("c1", (0, 0), 2), ("c2", (5, 5), 1)), traffic=T3,
               shifts={"c1": {"start": 0, "end": 99999}})
        with fake_policy(greedy):
            a, _ = place(s, 100)
            b, _ = place(s, 200, scheduled_for=3000)
            s.report("c1", rep("picked_up", a, 1300))
        return s, a, b

    def test_roundtrip(self):
        s, a, b = self.build()
        doc = s.to_doc()
        self.assertEqual(doc["traffic"], T3)
        self.assertEqual(doc["couriers"]["c1"]["shift"], {"start": 0, "end": 99999})
        self.assertEqual(doc["couriers"]["c1"]["last_report_at"], 1300)
        self.assertIsNone(doc["couriers"]["c2"]["last_report_at"])
        self.assertEqual([o["scheduled_for"] for o in doc["orders"]], [None, 3000])
        again = State.from_doc(copy.deepcopy(doc))
        self.assertEqual(again.to_doc(), doc)
        self.assertEqual(again.get_order(b)[1], s.get_order(b)[1])

    def test_delta_replay_matches(self):
        s = mk(traffic=T3, shifts={"c1": {"start": 0, "end": 99999}})
        i = mk(traffic=T3, shifts={"c1": {"start": 0, "end": 99999}})
        with fake_policy(greedy):
            for call in (lambda: s.place_order("u1", order_body(100)),
                         lambda: s.place_order("u1", order_body(200, scheduled_for=3000)),
                         lambda: s.tick({"at": 400})):
                _, _, d = call()
                i.apply_delta(copy.deepcopy(d))
        self.assertEqual(i.to_doc(), s.to_doc())

    def rejects(self, f):
        s, a, b = self.build()
        doc = copy.deepcopy(s.to_doc())
        f(doc)
        with self.assertRaises(ValueError):
            State.from_doc(doc)

    def test_rejects(self):
        self.rejects(lambda d: d.pop("traffic"))
        self.rejects(lambda d: d.__setitem__("traffic", []))
        self.rejects(lambda d: d["traffic"].__setitem__(0, {"from": 1, "seconds_per_block": 20}))
        self.rejects(lambda d: d["traffic"][1].__setitem__("from", 0))
        self.rejects(lambda d: d["traffic"][1].__setitem__("seconds_per_block", 4))
        self.rejects(lambda d: d["traffic"][1].__setitem__("seconds_per_block", 121))
        self.rejects(lambda d: d["traffic"][1].__setitem__("extra", 1))
        self.rejects(lambda d: d["couriers"]["c1"].pop("shift"))
        self.rejects(lambda d: d["couriers"]["c1"].pop("last_report_at"))
        self.rejects(lambda d: d["couriers"]["c1"]["shift"].__setitem__("end", 0))
        self.rejects(lambda d: d["couriers"]["c1"]["shift"].__setitem__("start", -1))
        self.rejects(lambda d: d["couriers"]["c1"]["shift"].__setitem__("extra", 0))
        self.rejects(lambda d: d["couriers"]["c1"].__setitem__("shift", 5))
        self.rejects(lambda d: d["couriers"]["c1"].__setitem__("last_report_at", d["max_at"] + 1))
        self.rejects(lambda d: d["couriers"]["c1"].__setitem__("last_report_at", "1"))
        self.rejects(lambda d: d["orders"][0].pop("scheduled_for"))
        self.rejects(lambda d: d["orders"][1].__setitem__("scheduled_for", 5))  # below placed_at + prep
        self.rejects(lambda d: d["orders"][1].__setitem__("scheduled_for", 3001))  # ready_at mismatch
        self.rejects(lambda d: d["orders"][1].__setitem__("scheduled_for", "3000"))
        self.rejects(lambda d: d["orders"][0].__setitem__("promised_by", d["orders"][0]["promised_by"] + 1))
        self.rejects(lambda d: d["orders"][1].__setitem__("promised_by", d["orders"][1]["promised_by"] - 400))


if __name__ == "__main__":
    unittest.main()
