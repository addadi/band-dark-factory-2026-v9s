"""as_of: every cell of (as_of vs each event time) for orders, summary rules, parameter table."""
import unittest

from app import history, money
from app.domain import ApiError


def order(**kw):
    o = {"order_id": "o1", "customer_id": "u1", "restaurant_id": "r1", "dropoff": {"x": 1, "y": 2}, "price": 8400,
         "status": "delivered", "placed_at": 100, "ready_at": 200, "promised_by": 1000, "courier_id": "c1",
         "dispatched_at": 150, "picked_up_at": 300, "delivered_at": 700}
    o.update(kw)
    return o


class OrderAsOf(unittest.TestCase):
    def test_every_boundary(self):
        o = order()
        cells = [  # t -> (status, courier_id, dispatched_at, picked_up_at, delivered_at)
            (99, None),
            (100, ("placed", None, None, None, None)),
            (149, ("placed", None, None, None, None)),
            (150, ("dispatched", "c1", 150, None, None)),
            (299, ("dispatched", "c1", 150, None, None)),
            (300, ("picked_up", "c1", 150, 300, None)),
            (699, ("picked_up", "c1", 150, 300, None)),
            (700, ("delivered", "c1", 150, 300, 700)),
            (5000, ("delivered", "c1", 150, 300, 700)),
        ]
        for t, want in cells:
            got = history.order_as_of(o, t)
            if want is None:
                self.assertIsNone(got, t)
            else:
                self.assertEqual((got["status"], got["courier_id"], got["dispatched_at"], got["picked_up_at"],
                                  got["delivered_at"]), want, t)

    def test_same_second_events(self):
        o = order(placed_at=100, dispatched_at=100, picked_up_at=200, delivered_at=200)
        self.assertEqual(history.order_as_of(o, 100)["status"], "dispatched")
        self.assertEqual(history.order_as_of(o, 200)["status"], "delivered")

    def test_undispatched_order_keeps_null_courier(self):
        o = order(status="placed", courier_id=None, dispatched_at=None, picked_up_at=None, delivered_at=None)
        got = history.order_as_of(o, 1000)
        self.assertEqual((got["status"], got["courier_id"]), ("placed", None))

    def test_input_not_mutated_and_other_fields_untouched(self):
        o = order()
        before = dict(o)
        got = history.order_as_of(o, 120)
        self.assertEqual(o, before)
        for k in ("order_id", "customer_id", "restaurant_id", "dropoff", "price", "placed_at", "ready_at", "promised_by"):
            self.assertEqual(got[k], o[k])


class EtaInThePast(unittest.TestCase):
    def test_eta_null_at_every_time(self):
        o = order(eta=999, scheduled_for=None)
        for t in (100, 150, 300, 699, 700, 5000):
            self.assertIsNone(history.order_as_of(o, t)["eta"], t)
        self.assertEqual(o["eta"], 999)


def placed(**kw):
    kw.setdefault("courier_id", None)
    kw.setdefault("dispatched_at", None)
    kw.setdefault("picked_up_at", None)
    kw.setdefault("delivered_at", None)
    kw.setdefault("status", "placed")
    return order(**kw)


class Stage4Order(unittest.TestCase):
    """cancelled_at, second pickup, dispatch_log ([courier, from_at, to_at|None]) at every boundary."""

    def test_cancelled_cells(self):
        o = placed(cancelled_at=500, status="cancelled")
        cells = {99: None, 100: ("placed", None), 499: ("placed", None), 500: ("cancelled", 500), 5000: ("cancelled", 500)}
        for t, want in cells.items():
            got = history.order_as_of(o, t, [])
            if want is None:
                self.assertIsNone(got, t)
            else:
                self.assertEqual((got["status"], got["cancelled_at"]), (want[0], want[1]), t)
                self.assertIsNone(got["courier_id"])
                self.assertIsNone(got["dispatched_at"])

    def test_cancelled_after_an_earlier_dispatch_that_went_back(self):
        # dispatched 150 to c1, c1 went offline at 400, cancelled 450
        o = placed(cancelled_at=450, status="cancelled")
        log = [["c1", 150, 400]]
        for t, status, cid, dat, can in [(149, "placed", None, None, None), (150, "dispatched", "c1", 150, None),
                                         (399, "dispatched", "c1", 150, None), (400, "placed", None, None, None),
                                         (449, "placed", None, None, None), (450, "cancelled", None, None, 450)]:
            got = history.order_as_of(o, t, log)
            self.assertEqual((got["status"], got["courier_id"], got["dispatched_at"], got["cancelled_at"]),
                             (status, cid, dat, can), t)

    def test_second_pickup_status(self):
        o = order(second_restaurant_id="r2", second_ready_at=250, picked_up_at=300, second_picked_up_at=400,
                  delivered_at=None, status="picked_up")
        log = [["c1", 150, None]]
        for t, status, pk, sk in [(299, "dispatched", None, None), (300, "dispatched", 300, None),
                                  (399, "dispatched", 300, None), (400, "picked_up", 300, 400),
                                  (9999, "picked_up", 300, 400)]:
            got = history.order_as_of(o, t, log)
            self.assertEqual((got["status"], got["picked_up_at"], got["second_picked_up_at"]), (status, pk, sk), t)
        # only the second pickup made so far
        o2 = order(second_restaurant_id="r2", second_ready_at=250, picked_up_at=500, second_picked_up_at=300,
                   delivered_at=None, status="picked_up")
        got = history.order_as_of(o2, 400, log)
        self.assertEqual((got["status"], got["picked_up_at"], got["second_picked_up_at"]), ("dispatched", None, 300))

    def test_redispatch_after_return(self):
        # c1 held it 150..400 (offline), c2 got it at 420; delivered 800
        o = order(courier_id="c2", dispatched_at=420, picked_up_at=500, delivered_at=800)
        log = [["c1", 150, 400], ["c2", 420, None]]
        for t, status, cid, dat in [(149, "placed", None, None), (150, "dispatched", "c1", 150), (399, "dispatched", "c1", 150),
                                    (400, "placed", None, None), (419, "placed", None, None), (420, "dispatched", "c2", 420),
                                    (500, "picked_up", "c2", 420), (800, "delivered", "c2", 420)]:
            got = history.order_as_of(o, t, log)
            self.assertEqual((got["status"], got["courier_id"], got["dispatched_at"]), (status, cid, dat), t)

    def test_undone_stop_never_made(self):
        # the report taking the pickup was undone: the record has picked_up_at null; an order dispatched since went back
        o = order(courier_id="c1", dispatched_at=150, picked_up_at=None, delivered_at=None, status="dispatched")
        log = [["c1", 150, None]]
        got = history.order_as_of(o, 9999, log)
        self.assertEqual((got["status"], got["picked_up_at"]), ("dispatched", None))
        back = placed()
        got = history.order_as_of(back, 330, [["c1", 310, 320]])  # dispatched 310, taken back by an undo at 320
        self.assertEqual((got["status"], got["courier_id"]), ("placed", None))
        got = history.order_as_of(back, 319, [["c1", 310, 320]])
        self.assertEqual((got["status"], got["courier_id"], got["dispatched_at"]), ("dispatched", "c1", 310))

    def test_default_log_from_the_order_itself(self):
        got = history.order_as_of(order(), 200)
        self.assertEqual((got["status"], got["courier_id"]), ("dispatched", "c1"))

    def test_input_not_mutated(self):
        o = placed(cancelled_at=500, status="cancelled")
        before = dict(o)
        history.order_as_of(o, 100, [])
        self.assertEqual(o, before)


class Stage4Summary(unittest.TestCase):
    def test_cancelled_counts_and_values(self):
        ents = [
            order(order_id="a", placed_at=0, promised_by=1000, delivered_at=900),
            placed(order_id="b", placed_at=10, promised_by=1000, cancelled_at=500, status="cancelled"),
            placed(order_id="c", placed_at=20, promised_by=1000, cancelled_at=3500, status="cancelled"),
            placed(order_id="d", placed_at=30, promised_by=1000),
        ]
        s = FakeState(ents)
        S = history.summary_as_of
        r = S(s, 499)
        self.assertEqual((r["accepted"], r["cancelled"], r["delivered"], r["value"]), (4, 0, 0, 0))
        r = S(s, 500)
        self.assertEqual((r["accepted"], r["cancelled"]), (4, 1))
        # t=2801: d past promised+1800 -> penalised; c (cancelled only later) is valued as it stood: penalised; b is 0
        r = S(s, 2801)
        self.assertEqual(r["cancelled"], 1)
        self.assertEqual(r["value"], 8400 + 2 * -(8400 // 2))
        # t=3500: c cancelled -> its penalty is gone (value 0 even if counted lost before)
        r = S(s, 3500)
        self.assertEqual((r["cancelled"], r["value"]), (2, 8400 + -(8400 // 2)))

    def test_totals_sum_both_restaurants(self):
        o = order(order_id="x", second_restaurant_id="r2")
        s = FakeState([o])
        s.led[0].update({"restaurant": 2940, "second_restaurant": 2940, "courier": 600, "platform": 1920,
                         "second_restaurant_id": "r2"})
        r = history.summary_as_of(s, 5000)
        self.assertEqual((r["restaurant_total"], r["courier_total"], r["platform_total"]), (5880, 600, 1920))


class ParseAsOf(unittest.TestCase):
    def test_table(self):
        ok = {"0": 0, "5": 5, "100": 100, "007": 7}
        for v, want in ok.items():
            self.assertEqual(history.parse_as_of({"as_of": [v]}, 100), want, v)
        self.assertIsNone(history.parse_as_of({}, 100))
        for v in ["101", "-1", "1.5", "", " 3", "3 ", "+3", "abc", "1e2", "٣", "9" * 30]:
            with self.assertRaises(ApiError, msg=repr(v)) as cm:
                history.parse_as_of({"as_of": [v]}, 100)
            self.assertEqual((cm.exception.status, cm.exception.code), (422, "validation_failed"))
        with self.assertRaises(ApiError):
            history.parse_as_of({"as_of": ["1", "2"]}, 100)


class FakeState:
    def __init__(self, orders):
        self.orders = {o["order_id"]: o for o in orders}
        self.led, self.ledger_idx = [], {}
        for o in orders:
            if o["delivered_at"] is not None:
                self.ledger_idx[o["order_id"]] = len(self.led)
                self.led.append({"order_id": o["order_id"], "restaurant": 70, "courier": 20, "platform": 10})


class SummaryAsOf(unittest.TestCase):
    def setUp(self):
        self.s = FakeState([
            order(order_id="a", placed_at=0, promised_by=1000, delivered_at=900),   # on time
            order(order_id="b", placed_at=50, promised_by=1000, delivered_at=1500),  # 500 late
            order(order_id="c", placed_at=60, promised_by=1000, delivered_at=3000),  # 2000 late
            order(order_id="d", placed_at=70, promised_by=1000, status="placed", courier_id=None, dispatched_at=None,
                  picked_up_at=None, delivered_at=None),
        ])

    def test_counts_and_value_over_time(self):
        S = history.summary_as_of
        self.assertEqual(S(self.s, 0)["accepted"], 1)
        r = S(self.s, 55)
        self.assertEqual((r["at"], r["accepted"], r["delivered"], r["value"]), (55, 2, 0, 0))
        r = S(self.s, 900)
        self.assertEqual((r["accepted"], r["delivered"], r["value"], r["restaurant_total"]), (4, 1, 8400, 70))
        # t=1500: b delivered 500 late; d, c undelivered, none past promised+1800 yet
        r = S(self.s, 1500)
        self.assertEqual((r["delivered"], r["value"]), (2, 8400 + money.order_value(8400, 500)))
        self.assertEqual((r["restaurant_total"], r["courier_total"], r["platform_total"]), (140, 40, 20))
        # t=2801: c and d are past promised_by+1800 and undelivered: both penalised
        r = S(self.s, 2801)
        self.assertEqual(r["value"], 8400 + money.order_value(8400, 500) + 2 * -(8400 // 2))
        # t=3000: c delivered 2000 late (-floor(price/2)), d penalised
        r = S(self.s, 3000)
        self.assertEqual((r["delivered"], r["value"]), (3, 8400 + money.order_value(8400, 500) + 2 * -(8400 // 2)))

    def test_boundary_penalty_is_strictly_past(self):
        s = FakeState([order(order_id="x", placed_at=0, promised_by=1000, status="placed", courier_id=None,
                             dispatched_at=None, picked_up_at=None, delivered_at=None)])
        self.assertEqual(history.summary_as_of(s, 2800)["value"], 0)
        self.assertEqual(history.summary_as_of(s, 2801)["value"], -(8400 // 2))


if __name__ == "__main__":
    unittest.main()
