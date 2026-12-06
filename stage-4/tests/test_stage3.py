"""Stage 3 (Builder B): traffic, shifts, scheduled orders, late reports, guards on shift, doc v3."""
import copy
import heapq
import random
import types
import unittest
from unittest import mock

from app import domain, traffic, validate
from app.domain import ApiError, State

from tests.test_domain import (S, check_response, err, fake_policy, greedy, mk, order_body, place, rep,
                               scripted)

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


class LateReports(unittest.TestCase):
    """A report may be below the highest accepted `at`; stale only against the courier's own previous
    report and (picked_up) the order's dispatched_at."""

    def setup(self, **kw):
        s = mk((("c1", (0, 0), 1), ("c2", (0, 0), 1)), **kw)
        with fake_policy(greedy):
            a, _ = place(s, 100)            # c1, ready 700
            b, _ = place(s, 150)            # c2, ready 750
            s.report("c2", rep("picked_up", b, 3000))   # highest accepted at: 3000
        return s, a, b

    def test_late_accepted_effects_at_own_at(self):
        s, a, b = self.setup()
        with fake_policy(greedy):
            st, body, delta = s.report("c1", rep("picked_up", a, 800))
        self.assertEqual(st, 200)
        o = s.orders[a]
        self.assertEqual((o["status"], o["picked_up_at"]), ("picked_up", 800))
        self.assertEqual(s.couriers["c1"]["location"], {"x": 10, "y": 0})
        self.assertEqual(s.couriers["c1"]["last_report_at"], 800)
        self.assertEqual(s.max_at, 3000)
        self.assertEqual(delta["max_at"], 3000)
        self.assertEqual(s.couriers["c1"]["leave_at"], 3000)  # leaves its stop at the highest accepted at

    def test_late_accepted_cells(self):
        # (event sequence for c1) -> status of the last report
        s, a, b = self.setup()
        with fake_policy(greedy):
            cells = [("picked_up", 700, 200),     # at == ready_at, == well below max_at
                     ("delivered", 700, 200),     # equal to its previous accepted report
                     ]
            for ev, at, want in cells:
                st = s.report("c1", rep(ev, a, at))[0]
                self.assertEqual(st, want, (ev, at))
        self.assertEqual(s.orders[a]["delivered_at"], 700)
        self.assertEqual(s.max_at, 3000)

    def test_stale_cells(self):
        s, a, b = self.setup()
        with fake_policy(greedy):
            s.report("c1", rep("picked_up", a, 900))
            # below the courier's previous report (either event)
            self.assertEqual(err(s.report, "c1", rep("delivered", a, 899)), (409, "stale_time"))
            self.assertEqual(err(s.report, "c1", rep("picked_up", a, 100)), (409, "stale_time"))
            # equal is fine; a delivery below the pickup is stale because the pickup was the previous report
            st, _, _ = s.report("c1", rep("delivered", a, 900))
            self.assertEqual(st, 200)
            # delivered-then-new-order: below the delivery report is stale, at it is fine
        self.assertEqual(s.orders[a]["delivered_at"], 900)

    def test_stale_after_delivery_report(self):
        s, a, b = self.setup()
        with fake_policy(greedy):
            c, _ = place(s, 3000)  # pending (both busy... c2 holds b) -> goes to c1 only once free
            s.report("c1", rep("picked_up", a, 900))
            st, body, _ = s.report("c1", rep("delivered", a, 1000))
            self.assertEqual(body["dispatches"], [{"courier_id": "c1", "order_id": c}])
            self.assertEqual(s.orders[c]["dispatched_at"], 3000)  # at the highest accepted at
            # pickup of the new order below its dispatched_at is stale; below c1's last report too
            self.assertEqual(err(s.report, "c1", rep("picked_up", c, 2999)), (409, "stale_time"))
            self.assertEqual(err(s.report, "c1", rep("picked_up", c, 999)), (409, "stale_time"))
            self.assertEqual(s.orders[c]["status"], "dispatched")

    def test_dispatched_at_stale_precedes_not_ready_and_wrong_state(self):
        s = mk((("c1", (0, 0), 1),))
        with fake_policy(greedy):
            a, _ = place(s, 500)           # ready 1100, dispatched 500
            s.tick({"at": 4000})
        # at 400 < dispatched_at 500: stale (not not_ready)
        self.assertEqual(err(s.report, "c1", rep("picked_up", a, 400)), (409, "stale_time"))
        # at 500..1099: dispatched ok, but not ready
        self.assertEqual(err(s.report, "c1", rep("picked_up", a, 500)), (409, "not_ready"))
        self.assertEqual(err(s.report, "c1", rep("picked_up", a, 1099)), (409, "not_ready"))
        with fake_policy(greedy):
            st, _, _ = s.report("c1", rep("picked_up", a, 1100))
        self.assertEqual(st, 200)

    def test_dispatched_at_stale_applies_to_an_order_of_another_courier(self):
        s = mk((("c1", (0, 0), 1), ("c2", (0, 0), 1)))
        with fake_policy(scripted(dispatches=lambda v, e: [["c1", e["order"]["order_id"]]]
                                  if e["kind"] == "order" else [])):
            a, _ = place(s, 500)           # dispatched to c1 at 500; c2 has made no report
        before = s.to_doc()
        # c2 reports picked_up of c1's order below its dispatched_at: stale_time, not wrong_order
        self.assertEqual(err(s.report, "c2", rep("picked_up", a, 499)), (409, "stale_time"))
        # at or above it, the order is not c2's: wrong_order
        self.assertEqual(err(s.report, "c2", rep("picked_up", a, 500)), (409, "wrong_order"))
        # an unknown id has no dispatched_at: wrong_order
        self.assertEqual(err(s.report, "c2", rep("picked_up", "ord-9999999", 1)), (409, "wrong_order"))
        # delivered is not covered by the dispatched_at rule
        self.assertEqual(err(s.report, "c2", rep("delivered", a, 1)), (409, "wrong_order"))
        self.assertEqual(s.to_doc(), before)

    def test_dispatched_at_stale_for_an_undispatched_order_does_not_apply(self):
        s = mk((("c1", (0, 0), 1),))
        with fake_policy(scripted(accept=True, dispatches=[])):
            a, _ = place(s, 500)           # placed, never dispatched
        self.assertEqual(err(s.report, "c1", rep("picked_up", a, 1)), (409, "wrong_order"))

    def test_dispatched_at_rule_is_for_picked_up_only(self):
        s = mk((("c1", (0, 0), 1),))
        with fake_policy(greedy):
            a, _ = place(s, 500)
            s.tick({"at": 4000})
        # a delivered report before pickup: wrong_state, whatever its at (the stale rule does not apply)
        self.assertEqual(err(s.report, "c1", rep("delivered", a, 400)), (409, "wrong_state"))

    def test_stale_precedes_wrong_order(self):
        s, a, b = self.setup()
        with fake_policy(greedy):
            s.report("c1", rep("picked_up", a, 900))
        self.assertEqual(err(s.report, "c1", rep("picked_up", "ord-nope", 800)), (409, "stale_time"))
        self.assertEqual(err(s.report, "c1", rep("picked_up", "ord-nope", 900)), (409, "wrong_order"))

    def test_other_courier_does_not_make_stale(self):
        s, a, b = self.setup()
        # c2 reported at 3000; c1 has no report: 800 is not stale for c1, though below the highest at
        with fake_policy(greedy):
            self.assertEqual(s.report("c1", rep("picked_up", a, 800))[0], 200)

    def test_refused_late_report_changes_nothing(self):
        s, a, b = self.setup()
        before = s.to_doc()
        with fake_policy(greedy):
            self.assertEqual(err(s.report, "c1", rep("picked_up", a, 99)), (409, "stale_time"))
            self.assertEqual(err(s.report, "c1", rep("picked_up", a, 699)), (409, "not_ready"))
        self.assertEqual(s.to_doc(), before)

    def test_ordinary_report_raises_highest_at(self):
        s, a, b = self.setup()
        with fake_policy(greedy):
            s.report("c1", rep("picked_up", a, 3500))
        self.assertEqual(s.max_at, 3500)
        self.assertEqual(s.couriers["c1"]["last_report_at"], 3500)

    def test_place_and_tick_still_stale_below_highest(self):
        s, a, b = self.setup()
        with fake_policy(greedy):
            self.assertEqual(err(s.place_order, "u1", order_body(2999)), (409, "stale_time"))
            self.assertEqual(err(s.tick, {"at": 2999}), (409, "stale_time"))
            s.report("c1", rep("picked_up", a, 800))   # late report does not lower it
            self.assertEqual(err(s.tick, {"at": 2999}), (409, "stale_time"))
            self.assertEqual(s.tick({"at": 3000})[0], 200)

    def test_value_follows_delivered_at_after_undelivered(self):
        s, a, b = self.setup()
        with fake_policy(greedy):
            s.report("c1", rep("picked_up", a, 800))
            promised = s.orders[a]["promised_by"]
            s.tick({"at": promised + 1801 + 3000})
        v_undelivered = s.summary()[1]["value"]
        self.assertEqual(v_undelivered, -(10000 // 2) * 2)  # both orders undelivered and over 1800 s late
        with fake_policy(greedy):
            s.report("c1", rep("delivered", a, promised - 10))  # on time at its own at
        self.assertEqual(s.summary()[1]["value"], 10000 - 5000)  # a counts in full, b is still undelivered
        self.assertEqual(s.orders[a]["delivered_at"], promised - 10)

    def test_ledger_in_acceptance_order(self):
        s, a, b = self.setup()
        with fake_policy(greedy):
            s.report("c2", rep("delivered", b, 3100))
            s.report("c1", rep("picked_up", a, 800))
            s.report("c1", rep("delivered", a, 900))   # delivered earlier in time, accepted later
        self.assertEqual([e["order_id"] for e in s.ledger({"limit": 10})[1]["entries"]], [b, a])

    def test_late_report_pay_unchanged(self):
        s, a, b = self.setup()
        with fake_policy(greedy):
            s.report("c1", rep("picked_up", a, 800))
            s.report("c1", rep("delivered", a, 900))
        e = [x for x in s.ledger({"limit": 10})[1]["entries"] if x["order_id"] == a][0]
        self.assertEqual(e["courier"], 600 + 10 * 20)

    def test_decisions_made_at_highest_at(self):
        s, a, b = self.setup()
        seen = []

        def pol(v, e, d):
            seen.append((v["at"], v["max_at"], e["at"], v["couriers"]["c1"]["leave_at"]))
            return greedy(v, e, d)

        with fake_policy(pol):
            s.report("c1", rep("picked_up", a, 800))
        self.assertEqual(seen, [(3000, 3000, 800, 3000)])

    def test_dispatch_after_late_report_uses_highest_at_for_shift(self):
        # c1's shift ends at 1000: a late report at 900 still dispatches nothing to it at 3000
        s, a, b = self.setup(shifts={"c1": {"start": 0, "end": 1000}})
        with fake_policy(greedy):
            c, _ = place(s, 3000)
            s.report("c1", rep("picked_up", a, 800))
            st, body, _ = s.report("c1", rep("delivered", a, 900))
        self.assertEqual(body["dispatches"], [])
        self.assertEqual(s.orders[c]["status"], "placed")

    def test_route_empty_after_late_delivery_has_no_leave(self):
        s, a, b = self.setup()
        with fake_policy(scripted(dispatches=[])):
            s.report("c1", rep("picked_up", a, 800))
            s.report("c1", rep("delivered", a, 900))
        self.assertIsNone(s.couriers["c1"]["leave_at"])

    def test_replay_of_late_report_delta(self):
        s, a, b = self.setup()
        with fake_policy(greedy):
            _, _, d1 = s.report("c1", rep("picked_up", a, 800))
            _, _, d2 = s.report("c1", rep("delivered", a, 900))
        i = mk((("c1", (0, 0), 1), ("c2", (0, 0), 1)))
        with fake_policy(greedy):
            place(i, 100)
            place(i, 150)
            i.report("c2", rep("picked_up", b, 3000))
        # replay: the deltas, applied to a copy of the state before them
        j = State.from_doc(copy.deepcopy(self.setup()[0].to_doc()))
        j.apply_delta(copy.deepcopy(d1))
        j.apply_delta(copy.deepcopy(d2))
        self.assertEqual(j.to_doc(), s.to_doc())


class ViewV3(unittest.TestCase):
    def test_view_fields(self):
        s = mk((("c1", (0, 0), 1), ("c2", (0, 0), 1)), traffic=T3, shifts={"c1": {"start": 10, "end": 90000}})
        got = []

        def pol(v, e, d):
            got.append(copy.deepcopy((v, e)))
            return greedy(v, e, d)

        with fake_policy(pol):
            a, _ = place(s, 100, scheduled_for=900)
            s.report("c1", rep("picked_up", a, 1000))
        v, e = got[0]
        self.assertEqual(v["traffic"], T3)
        self.assertEqual(v["couriers"]["c1"]["shift"], {"start": 10, "end": 90000})
        self.assertIsNone(v["couriers"]["c2"]["shift"])
        self.assertIsNone(v["couriers"]["c1"]["last_report_at"])
        self.assertEqual(e["order"]["scheduled_for"], 900)
        v, e = got[1]
        self.assertEqual(v["orders"][a]["scheduled_for"], 900)
        self.assertEqual(v["couriers"]["c1"]["last_report_at"], 1000)  # the report is already accepted


class Eta(unittest.TestCase):
    def test_rendered_everywhere_and_null_otherwise(self):
        s = mk((("c1", (0, 0), 1),))
        with fake_policy(scripted(dispatches=lambda v, e: [["c1", e["order"]["order_id"]]] if e["kind"] == "order"
                                  and not v["orders"] else [])):
            a, body = place(s, 100)
            b, body2 = place(s, 110)   # pending behind it
        self.assertEqual(body["order"]["eta"], 700 + 20 * 20)    # wait for ready 700, then 20 blocks
        self.assertIsNone(body2["order"]["eta"])
        self.assertEqual(s.get_order(a)[1]["eta"], 700 + 400)
        self.assertIsNone(s.get_order(b)[1]["eta"])
        lst = s.list_orders({"limit": 10})[1]["orders"]
        self.assertEqual([o["eta"] for o in lst], [1100, None])
        # picked up, delivered
        s.report("c1", rep("picked_up", a, 800))
        self.assertEqual(s.get_order(a)[1]["eta"], 800 + 400)
        s.report("c1", rep("delivered", a, 1200))
        self.assertIsNone(s.get_order(a)[1]["eta"])

    def test_eta_not_before_highest_at(self):
        s = mk((("c1", (0, 0), 1), ("c2", (0, 0), 1)))
        with fake_policy(greedy):
            a, _ = place(s, 100)
            s.tick({"at": 9000})
        # the unreported pickup is made no earlier than 9000, the dropoff 20 blocks (400 s) later
        self.assertEqual(s.get_order(a)[1]["eta"], 9000 + 400)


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


def run_day3(seed, couriers=6, orders=70):
    """A day with traffic, shifts, scheduled orders and late reports (the courier app's reports reach the
    service after other events). Checks per response; returns the state and every delta."""
    rnd = random.Random(seed)
    cs = tuple(("c%d" % i, (rnd.randrange(0, 60), rnd.randrange(0, 60)), rnd.randint(1, 3)) for i in range(couriers))
    shifts = {}
    for cid, _, _ in cs:
        if rnd.random() < 0.6:
            a = rnd.randrange(0, 6000)
            shifts[cid] = {"start": a, "end": a + rnd.randrange(3000, 30000)}
    table, f = [{"from": 0, "seconds_per_block": rnd.choice([10, 20, 40])}], 0
    for _ in range(rnd.randrange(0, 5)):
        f += rnd.randrange(500, 8000)
        table.append({"from": f, "seconds_per_block": rnd.choice([5, 10, 20, 60, 120])})
    s = mk(cs, rests={"r1": (10, 12), "r2": (50, 40), "r3": (30, 30)}, traffic=table, shifts=shifts)
    heap, deltas, seq, waiting = [], [], 0, {}
    for i in range(orders):
        heapq.heappush(heap, (rnd.randrange(0, 12000), 1, i, "order", None))
    for t in range(0, 40000, 90):
        heapq.heappush(heap, (t, 2, t, "tick", None))
    late_seen = [0]

    def policy(view, event, deadline):
        pend = list(view["pending"]) + ([event["order"]["order_id"]] if event["kind"] == "order" else [])
        room = {cid: c["capacity"] - len(c["order_ids"]) for cid, c in view["couriers"].items()}
        ds = []
        for oid in pend:
            cands = [cid for cid in sorted(room) if room[cid] > 0]
            if cands:
                cid = rnd.choice(cands)  # sometimes off shift: the guard must refuse it
                room[cid] -= 1
                ds.append([cid, oid])
        return {"accept": rnd.random() < 0.95, "plans": {}, "dispatches": ds, "routes": {}}

    with mock.patch.object(domain, "_select", lambda: ("optx", types.SimpleNamespace(decide=policy))):
        while heap:
            key, _, _, kind, arg = heapq.heappop(heap)
            before = {cid: (list(c["route"]), list(c["order_ids"])) for cid, c in s.couriers.items()}
            highest, own = s.max_at, None
            lasts = {cid: c["last_report_at"] for cid, c in s.couriers.items()}
            try:
                if kind == "order":
                    oc = rnd.choice(["r1", "r2", "r3"])
                    sf = key + 600 + rnd.randrange(0, 4000) if rnd.random() < 0.3 else None
                    st, body, delta = s.place_order("u1", order_body(
                        key, rid=oc, price=rnd.randrange(1000, 20000), drop=(rnd.randrange(80), rnd.randrange(80)),
                        scheduled_for=sf))
                    o = body["order"]
                    ready = sf if sf is not None else key + 600
                    assert (o["scheduled_for"], o["ready_at"]) == (sf, ready)
                    r = s.restaurants[oc]
                    assert o["promised_by"] == ready + traffic.travel(r, o["dropoff"], ready, table) + 900
                elif kind == "tick":
                    st, body, delta = s.tick({"at": key})
                else:
                    cid, ev, oid, at = arg
                    own = cid
                    waiting.pop(cid, None)
                    late_seen[0] += at < s.max_at
                    st, body, delta = s.report(cid, rep(ev, oid, at))  # a report is never refused here
                    assert s.orders[oid]["picked_up_at" if ev == "picked_up" else "delivered_at"] == at
                    assert s.couriers[cid]["last_report_at"] == at
            except ApiError as e:
                assert kind == "order" and e.code in ("no_capacity", "stale_time"), (kind, e.code)
                continue
            deltas.append(delta)
            check_response(s, body, before, own)
            assert s.max_at == max(highest, key if kind != "report" else arg[3]), "highest at"
            for cid, c in s.couriers.items():
                assert lasts[cid] is None or c["last_report_at"] >= lasts[cid]
            for d in body["dispatches"]:
                o = s.orders[d["order_id"]]
                assert o["dispatched_at"] == s.max_at
                assert domain._on_shift(s.couriers[d["courier_id"]], s.max_at), "on shift"
            for cid, c in s.couriers.items():
                if c["route"]:
                    assert c["leave_at"] is not None and c["leave_at"] <= s.max_at
            for o in s.list_orders({"limit": 200})[1]["orders"]:
                if o["status"] in ("dispatched", "picked_up"):
                    assert o["eta"] is not None and o["eta"] >= s.max_at, o
                else:
                    assert o["eta"] is None
            # the courier apps: arrive per the traffic at departure; the report reaches us after `lag` more
            for cid, c in s.couriers.items():
                if c["route"] and cid not in waiting:
                    stop = c["route"][0]
                    o = s.orders[stop["order_id"]]
                    r = s.restaurants[o["restaurant_id"]]
                    loc = {"x": r["x"], "y": r["y"]} if stop["action"] == "pickup" else o["dropoff"]
                    arrive = c["leave_at"] + traffic.travel(c["location"], loc, c["leave_at"], table)
                    if stop["action"] == "pickup":
                        arrive = max(arrive, o["ready_at"])
                    waiting[cid] = (stop["order_id"], stop["action"])
                    lag = rnd.choice([0, 0, 50, 400, 2500])
                    heapq.heappush(heap, (max(arrive, key) + lag, 0, seq, "report", (
                        cid, "picked_up" if stop["action"] == "pickup" else "delivered", stop["order_id"], arrive)))
                    seq += 1
    return s, deltas, late_seen[0]


class Day3(unittest.TestCase):
    def test_days_replay_roundtrip_and_late(self):
        late = 0
        for seed in range(1, 9):
            s, deltas, n = run_day3(seed)
            late += n
            i = State.from_doc(copy.deepcopy(_empty_like(s)))
            for d in deltas:
                i.apply_delta(copy.deepcopy(d))
            self.assertEqual(i.to_doc(), s.to_doc(), seed)
            self.assertEqual(State.from_doc(copy.deepcopy(s.to_doc())).to_doc(), s.to_doc(), seed)
            self.assertGreater(sum(1 for o in s.orders.values() if o["status"] == "delivered"), 0, seed)
        self.assertGreater(late, 0, "no late report was exercised")


def _empty_like(s):
    """The state document of a fresh reset with the same restaurants, couriers (shift too), customers, traffic."""
    doc = s.to_doc()
    doc["orders"], doc["ledger"], doc["plans"], doc["max_at"], doc["next_seq"] = [], [], {}, 0, 1
    for c in doc["couriers"].values():
        c["order_ids"], c["route"], c["leave_at"], c["delivered_count"], c["last_report_at"] = [], [], None, 0, None
        c["undo"], c["offline"] = None, False
    return doc


if __name__ == "__main__":
    unittest.main()
