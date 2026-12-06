"""Stage 4 (Builder B): cancellations, offline couriers, undone reports, two-restaurant orders."""
import copy
import heapq
import random
import types
import unittest
from unittest import mock

from app import domain, traffic, validate
from app.domain import ApiError, State

from tests.test_domain import S, err, fake_policy, greedy, mk, order_body, place, rep, scripted

P = lambda oid: S(oid, "pickup")          # noqa: E731
SP = lambda oid: S(oid, "second_pickup")  # noqa: E731
D = lambda oid: S(oid, "dropoff")         # noqa: E731


def off(at):
    return validate.report({"event": "offline", "at": at})


def undo(oid, at):
    return validate.report({"event": "undo", "order_id": oid, "at": at})


def sec(oid, at):
    return validate.report({"event": "second_picked_up", "order_id": oid, "at": at})


def cancel(s, oid, at):
    return s.cancel_order(oid, validate.cancel({"at": at}))


def mk2(couriers=(("c1", (0, 0), 1),), **kw):
    return mk(couriers, **kw)


def hold(**kw):
    return scripted(dispatches=[], **kw)


def vfail(fn, *a):
    try:
        fn(*a)
    except ApiError as e:
        return e.status, e.code
    raise AssertionError("no error")


def setroute(test, s, cid, stops):
    """Install a route with a policy answer (the first stop must be kept)."""
    with fake_policy(scripted(routes={cid: stops})):
        st, body, _ = s.tick({"at": s.max_at})
    test.assertEqual(s.couriers[cid]["route"], stops)


def check_state(s):
    """Per-response invariants of the state."""
    held = {}
    for cid, c in s.couriers.items():
        assert len(c["order_ids"]) <= c["capacity"]
        for oid in c["order_ids"]:
            assert oid not in held, "an order held by two couriers"
            held[oid] = cid
            o = s.orders[oid]
            assert o["courier_id"] == cid and o["status"] in ("dispatched", "picked_up")
        need = s._stops_needed(c)
        got = [(x["order_id"], x["action"]) for x in c["route"]]
        assert sorted(got) == sorted(need), (cid, got, need)
        pos = {g: i for i, g in enumerate(got)}
        for oid in c["order_ids"]:
            for a in ("pickup", "second_pickup"):
                if (oid, a) in pos:
                    assert pos[(oid, a)] < pos[(oid, "dropoff")]
        if c["undo"] is not None:
            assert c["undo"]["order_id"] in s.orders
    for oid, o in s.orders.items():
        assert (oid in s.pending) == (o["status"] == "placed")
        if o["status"] in ("placed", "cancelled"):
            assert o["courier_id"] is None and o["dispatched_at"] is None
            assert not o["dispatch_log"] or o["dispatch_log"][-1][2] is not None
        else:
            assert held.get(oid) == o["courier_id"] or o["status"] == "delivered"
            assert o["dispatch_log"][-1][2] is None and o["dispatch_log"][-1][1] == o["dispatched_at"]
        assert (o["cancelled_at"] is not None) == (o["status"] == "cancelled")
    assert list(s.pending) == sorted(s.pending, key=lambda x: s.order_idx[x]), "pending out of order"
    assert len(s.led) == sum(1 for o in s.orders.values() if o["status"] == "delivered")
    assert [e["order_id"] for e in s.led] == [e["order_id"] for e in s.led if s.orders[e["order_id"]]["status"] == "delivered"]
    assert {e["order_id"]: i for i, e in enumerate(s.led)} == s.ledger_idx
    # invariant 4: no idle courier on shift and not offline while an order is undispatched past promised_by
    idle = [c for c in s.couriers.values() if not c["route"] and domain._on_shift(c, s.max_at) and not c["offline"]]
    if idle:
        assert not [o for o in s.pending.values() if o["promised_by"] <= s.max_at], "invariant 4"


# ------------------------------------------------------------------ validation cells
class Validation(unittest.TestCase):
    def test_second_restaurant_cells(self):
        base = {"restaurant_id": "r1", "dropoff": {"x": 1, "y": 1}, "price": 5000, "at": 10}
        rests = {"r1": {"prep_seconds": 600}, "r2": {"prep_seconds": 300}}
        self.assertEqual(validate.order(dict(base, second_restaurant_id="r2"), rests)["second_restaurant_id"], "r2")
        self.assertIsNone(validate.order(base, rests)["second_restaurant_id"])
        for bad in ("r1", "nope", "", None, 5, ["r2"], {}, True):
            with self.assertRaises(ApiError, msg=repr(bad)) as cm:
                validate.order(dict(base, second_restaurant_id=bad), rests)
            self.assertEqual((cm.exception.status, cm.exception.code), (422, "validation_failed"))

    def test_scheduled_minimum_uses_first_restaurant_only(self):
        base = {"restaurant_id": "r1", "dropoff": {"x": 1, "y": 1}, "price": 5000, "at": 10, "second_restaurant_id": "r2"}
        rests = {"r1": {"prep_seconds": 300}, "r2": {"prep_seconds": 900}}
        self.assertEqual(validate.order(dict(base, scheduled_for=310), rests)["scheduled_for"], 310)
        with self.assertRaises(ApiError):
            validate.order(dict(base, scheduled_for=309), rests)

    def test_report_cells(self):
        ok = [{"event": "picked_up", "order_id": "o", "at": 1}, {"event": "second_picked_up", "order_id": "o", "at": 1},
              {"event": "delivered", "order_id": "o", "at": 1}, {"event": "undo", "order_id": "o", "at": 1},
              {"event": "offline", "at": 1}]
        for b in ok:
            r = validate.report(b)
            self.assertEqual((r["event"], r["order_id"], r["at"]), (b["event"], b.get("order_id"), 1))
        bad = [{"event": "offline", "order_id": "o", "at": 1}, {"event": "offline", "order_id": None, "at": 1},
               {"event": "offline"}, {"event": "offline", "at": 1, "x": 1}, {"event": "offline", "at": -1},
               {"event": "offline", "at": 1.0}, {"event": "offline", "at": True},
               {"event": "undo", "at": 1}, {"event": "undo", "order_id": 5, "at": 1},
               {"event": "undo", "order_id": "o", "at": 1, "x": 1}, {"event": "picked_up", "at": 1},
               {"event": "second_picked_up", "at": 1}, {"event": "second_picked_up", "order_id": 1, "at": 1},
               {"event": "delivered", "order_id": "o"}, {"event": "stop", "order_id": "o", "at": 1},
               {"event": 5, "order_id": "o", "at": 1}, {"order_id": "o", "at": 1}, [], None, "x"]
        for b in bad:
            with self.assertRaises(ApiError, msg=repr(b)):
                validate.report(b)

    def test_cancel_cells(self):
        self.assertEqual(validate.cancel({"at": 0}), {"at": 0})
        for b in ({}, {"at": -1}, {"at": 1.5}, {"at": "1"}, {"at": True}, {"at": 1, "x": 2}, [], None, {"at": None}):
            with self.assertRaises(ApiError, msg=repr(b)):
                validate.cancel(b)

    def test_status_filter_accepts_cancelled(self):
        self.assertEqual(validate.orders_query({"status": "cancelled"}, lambda x: True)["status"], "cancelled")


# ------------------------------------------------------------------ cancellations
class Cancel(unittest.TestCase):
    def test_cancel_placed(self):
        s = mk2()
        with fake_policy(hold()):
            a, _ = place(s, 100)
            st, body, delta = cancel(s, a, 150)
        self.assertEqual(st, 200)
        o = body["order"]
        self.assertEqual((o["status"], o["cancelled_at"], o["courier_id"], o["eta"]), ("cancelled", 150, None, None))
        self.assertEqual((body["dispatches"], body["routes"]), ([], []))
        self.assertEqual(s.max_at, 150)
        self.assertNotIn(a, s.pending)
        self.assertEqual(s.get_order(a)[1]["cancelled_at"], 150)
        self.assertEqual(delta["max_at"], 150)

    def test_too_late_every_other_status(self):
        s = mk2((("c1", (0, 0), 1),))
        with fake_policy(greedy):
            a, _ = place(s, 100)                                   # dispatched
            self.assertEqual(err(cancel, s, a, 200), (409, "too_late"))
            s.report("c1", rep("picked_up", a, 700))
            self.assertEqual(err(cancel, s, a, 800), (409, "too_late"))
            s.report("c1", rep("delivered", a, 1000))
            self.assertEqual(err(cancel, s, a, 1100), (409, "too_late"))
        with fake_policy(hold()):
            b, _ = place(s, 1200)
            cancel(s, b, 1200)
            self.assertEqual(err(cancel, s, b, 1300), (409, "too_late"))   # already cancelled

    def test_stale_before_too_late_and_nothing_changes(self):
        s = mk2()
        with fake_policy(hold()):
            a, _ = place(s, 100)
            s.tick({"at": 500})
            before = s.to_doc()
            self.assertEqual(err(cancel, s, a, 499), (409, "stale_time"))
            self.assertEqual(s.to_doc(), before)
            cancel(s, a, 500)                       # equal to the highest at is fine

    def test_too_late_changes_nothing_and_keeps_clock(self):
        s = mk2()
        with fake_policy(greedy):
            a, _ = place(s, 100)
            before = s.to_doc()
            self.assertEqual(err(cancel, s, a, 900), (409, "too_late"))
        self.assertEqual(s.to_doc(), before)
        self.assertEqual(s.max_at, 100)

    def test_never_dispatched_and_not_overdue(self):
        s = mk2()
        with fake_policy(greedy):
            s.place_order("u1", order_body(100))        # takes the only courier
            b, _ = place(s, 110)
            cancel(s, b, 120)
            for t in (130, 5000, 9000):
                st, body, _ = s.tick({"at": t})
                self.assertEqual(body["dispatches"], [])
            s.report("c1", rep("picked_up", "ord-0000001", 9500))
            st, body, _ = s.report("c1", rep("delivered", "ord-0000001", 9600))
        self.assertEqual(body["dispatches"], [])
        self.assertEqual(s.orders[b]["status"], "cancelled")
        # the policy naming a cancelled order does not dispatch it
        with fake_policy(scripted(dispatches=[["c1", b]])):
            st, body, _ = s.tick({"at": 9700})
        self.assertEqual(body["dispatches"], [])

    def test_value_zero_even_if_counted_lost(self):
        s = mk2()
        with fake_policy(hold()):
            s.report("c1", off(10))
            a, _ = place(s, 100)
            late = s.orders[a]["promised_by"] + 1801
            s.tick({"at": late})
            self.assertEqual(s.summary()[1]["value"], -5000)
            cancel(s, a, late)
        sm = s.summary()[1]
        self.assertEqual((sm["value"], sm["accepted"], sm["cancelled"], sm["delivered"]), (0, 1, 1, 0))

    def test_summary_counts_and_list_filter(self):
        s = mk2((("c1", (0, 0), 1),))
        with fake_policy(hold()):
            a, _ = place(s, 100)
            b, _ = place(s, 110)
            c, _ = place(s, 120)
            cancel(s, b, 130)
            cancel(s, a, 140)
        self.assertEqual(s.summary()[1]["cancelled"], 2)
        self.assertEqual(s.summary()[1]["accepted"], 3)
        got = s.list_orders({"limit": 10, "status": "cancelled"})[1]["orders"]
        self.assertEqual([o["order_id"] for o in got], [a, b])
        self.assertEqual([o["order_id"] for o in s.list_orders({"limit": 10, "status": "placed"})[1]["orders"]], [c])
        self.assertEqual(len(s.list_orders({"limit": 10})[1]["orders"]), 3)

    def test_decision_event_and_replay(self):
        s = mk2()
        i = State.from_doc(copy.deepcopy(s.to_doc()))
        got = []

        def pol(v, e, d):
            got.append((copy.deepcopy(v), copy.deepcopy(e)))
            return greedy(v, e, d)

        with fake_policy(hold()):
            _, _, d1 = s.place_order("u1", order_body(100))
        i.apply_delta(copy.deepcopy(d1))
        with fake_policy(pol):
            _, _, d2 = cancel(s, "ord-0000001", 200)
        i.apply_delta(copy.deepcopy(d2))
        self.assertEqual(got[0][1], {"kind": "cancel", "at": 200, "order_id": "ord-0000001"})
        self.assertEqual(got[0][0]["pending"], [])
        self.assertEqual(i.to_doc(), s.to_doc())

    def test_cancel_frees_the_policy_to_dispatch_others(self):
        s = mk2()
        with fake_policy(hold()):
            a, _ = place(s, 100)
            b, _ = place(s, 110)
        with fake_policy(scripted(dispatches=lambda v, e: [["c1", v["pending"][0]]] if v["pending"] else [])):
            st, body, _ = cancel(s, a, 200)
        self.assertEqual(body["dispatches"], [{"courier_id": "c1", "order_id": b}])
        self.assertEqual(s.orders[b]["dispatched_at"], 200)


# ------------------------------------------------------------------ two restaurants
class Two(unittest.TestCase):
    def test_fields_and_promised_by(self):
        s = mk2(traffic=[{"from": 0, "seconds_per_block": 20}, {"from": 1000, "seconds_per_block": 40}])
        with fake_policy(hold()):
            # r1 (10,0) prep 600, r2 (20,0) prep 600; placed 100: ready both 700; dropoff (30,0)
            a, body = place(s, 100, second="r2")
            o = body["order"]
            self.assertEqual((o["second_restaurant_id"], o["second_ready_at"], o["second_picked_up_at"]), ("r2", 700, None))
            self.assertEqual(o["ready_at"], 700)
            self.assertEqual(o["promised_by"], 700 + 10 * 20 + 10 * 20 + 900)
            # placed 500 -> ready 1100 (rate 40)
            a2, b2 = place(s, 500, second="r2")
            self.assertEqual(b2["order"]["promised_by"], 1100 + 10 * 40 + 10 * 40 + 900)
            c, b3 = place(s, 600)
            o3 = b3["order"]
            self.assertEqual((o3["second_restaurant_id"], o3["second_ready_at"], o3["second_picked_up_at"]),
                             (None, None, None))

    def test_ready_is_the_later_restaurant(self):
        s = mk2(rests={"r1": (10, 0), "r2": (20, 0)})
        s.restaurants["r2"]["prep_seconds"] = 1500
        with fake_policy(hold()):
            a, body = place(s, 100, second="r2")
        o = body["order"]
        self.assertEqual((o["ready_at"], o["second_ready_at"]), (700, 1600))
        self.assertEqual(o["promised_by"], 1600 + 200 + 200 + 900)

    def test_scheduled(self):
        s = mk2()
        with fake_policy(hold()):
            a, body = place(s, 100, second="r2", scheduled_for=2000)
        o = body["order"]
        self.assertEqual((o["ready_at"], o["second_ready_at"], o["scheduled_for"]), (2000, 2000, 2000))
        self.assertEqual(o["promised_by"], 2000 + 400 + 900)

    def test_stops_dispatch_order_and_status(self):
        s = mk2()
        with fake_policy(greedy):
            a, body = place(s, 100, second="r2")
        self.assertEqual(s.couriers["c1"]["route"], [P(a), SP(a), D(a)])
        self.assertEqual(s.get_courier("c1")[1]["status"], "to_pickup")
        self.assertEqual(s.orders[a]["status"], "dispatched")

    def test_reports_status_and_refusals(self):
        s = mk2()
        with fake_policy(greedy):
            a, _ = place(s, 100, second="r2")          # ready 700 / 700
            self.assertEqual(err(s.report, "c1", sec(a, 800)), (409, "wrong_state"))   # first stop is the pickup
            self.assertEqual(err(s.report, "c1", rep("delivered", a, 800)), (409, "wrong_state"))
            self.assertEqual(err(s.report, "c1", rep("picked_up", a, 699)), (409, "not_ready"))
            st, body, _ = s.report("c1", rep("picked_up", a, 700))
            self.assertEqual(s.orders[a]["status"], "dispatched")     # one pickup is not "picked up"
            self.assertEqual(s.orders[a]["picked_up_at"], 700)
            self.assertEqual(body["courier"]["route"], [S(a, "second_pickup"), D(a)])
            self.assertEqual(body["courier"]["status"], "to_pickup")
            self.assertEqual(s.couriers["c1"]["location"], {"x": 10, "y": 0})
            self.assertEqual(err(s.report, "c1", rep("delivered", a, 800)), (409, "wrong_state"))
            self.assertEqual(err(s.report, "c1", rep("picked_up", a, 800)), (409, "wrong_state"))
            st, body, _ = s.report("c1", sec(a, 750))
        o = s.orders[a]
        self.assertEqual((o["status"], o["second_picked_up_at"]), ("picked_up", 750))
        self.assertEqual(s.couriers["c1"]["location"], {"x": 20, "y": 0})
        self.assertEqual(body["courier"]["status"], "to_dropoff")
        with fake_policy(greedy):
            s.report("c1", rep("delivered", a, 900))
        self.assertEqual(s.orders[a]["status"], "delivered")

    def test_either_pickup_order(self):
        s = mk2()
        with fake_policy(scripted(dispatches=lambda v, e: [["c1", e["order"]["order_id"]]] if e["kind"] == "order" else [],
                                  routes=lambda v, e: {"c1": [SP("ord-0000001"), P("ord-0000001"), D("ord-0000001")]}
                                  if e["kind"] == "order" else {})):
            a, body = place(s, 100, second="r2")
        self.assertEqual(s.couriers["c1"]["route"], [SP(a), P(a), D(a)])
        self.assertEqual(body["routes"][0]["stops"], [SP(a), P(a), D(a)])
        self.assertEqual(s.get_courier("c1")[1]["status"], "to_pickup")
        with fake_policy(greedy):
            s.report("c1", sec(a, 800))
            self.assertEqual(s.orders[a]["status"], "dispatched")
            self.assertEqual(s.orders[a]["second_picked_up_at"], 800)
            s.report("c1", rep("picked_up", a, 900))
        self.assertEqual(s.orders[a]["status"], "picked_up")

    def test_dropoff_before_a_pickup_refused_by_the_route_guard(self):
        s = mk2()
        with fake_policy(greedy):
            a, _ = place(s, 100, second="r2")
        for bad in ([P(a), D(a), SP(a)], [D(a), P(a), SP(a)], [P(a), D(a)], [P(a), SP(a)], [P(a), SP(a), D(a), D(a)]):
            with fake_policy(scripted(routes={"c1": bad})):
                st, body, _ = s.tick({"at": 200})
            self.assertEqual(body["routes"], [], bad)
        with fake_policy(scripted(routes={"c1": [P(a), SP(a), D(a)]})):
            st, body, _ = s.tick({"at": 300})
        self.assertEqual(len(body["routes"]), 1)

    def test_not_ready_second(self):
        s = mk2()
        s.restaurants["r2"]["prep_seconds"] = 1500
        with fake_policy(greedy):
            a, _ = place(s, 100, second="r2")        # ready 700 / 1600
            s.report("c1", rep("picked_up", a, 700))
            self.assertEqual(err(s.report, "c1", sec(a, 1599)), (409, "not_ready"))
            self.assertEqual(s.report("c1", sec(a, 1600))[0], 200)

    def test_late_second_follows_the_picked_up_rules(self):
        s = mk2((("c1", (0, 0), 1), ("c2", (0, 0), 1)))
        with fake_policy(greedy):
            a, _ = place(s, 100, second="r2")        # c1, dispatched at 100
            b, _ = place(s, 150)                      # c2
            s.report("c2", rep("picked_up", b, 3000))          # highest at 3000
            s.report("c1", rep("picked_up", a, 800))           # late, accepted
            self.assertEqual(err(s.report, "c1", sec(a, 799)), (409, "stale_time"))   # below own previous report
            st, _, _ = s.report("c1", sec(a, 900))             # late, accepted
        self.assertEqual((st, s.orders[a]["second_picked_up_at"], s.max_at), (200, 900, 3000))
        # stale below dispatched_at of another courier's order
        with fake_policy(greedy):
            self.assertEqual(err(s.report, "c2", sec(a, 99)), (409, "stale_time"))

    def test_cancel_and_offline_interplay(self):
        s = mk2()
        with fake_policy(scripted(dispatches=lambda v, e: [["c1", e["order"]["order_id"]]] if e["kind"] == "order" else [],
                                  routes=lambda v, e: {"c1": [SP("ord-0000001"), P("ord-0000001"), D("ord-0000001")]}
                                  if e["kind"] == "order" else {})):
            a, _ = place(s, 100, second="r2")
        with fake_policy(greedy):
            s.report("c1", sec(a, 700))                  # one pickup made (the second one)
            self.assertEqual(err(cancel, s, a, 800), (409, "too_late"))
            st, body, _ = s.report("c1", off(800))       # offline: the order stays with the courier
        self.assertEqual(s.orders[a]["status"], "dispatched")
        self.assertEqual(s.couriers["c1"]["order_ids"], [a])
        self.assertEqual(s.couriers["c1"]["route"], [P(a), D(a)])
        # no pickup made: it goes back
        s2 = mk2()
        with fake_policy(greedy):
            b, _ = place(s2, 100, second="r2")
            s2.report("c1", off(200))
        self.assertEqual(s2.orders[b]["status"], "placed")
        self.assertEqual(s2.couriers["c1"]["route"], [])

    def test_money_split(self):
        for price, total, second in ((10000, 7000, 3500), (1001, 700, 350), (1003, 702, 351), (1009, 706, 353)):
            s = mk2()
            with fake_policy(greedy):
                a, _ = place(s, 100, second="r2", price=price)
                s.report("c1", rep("picked_up", a, 700))
                s.report("c1", sec(a, 800))
                s.report("c1", rep("delivered", a, 1000))
            e = s.ledger({"limit": 5})[1]["entries"][0]
            self.assertEqual(e["second_restaurant_id"], "r2")
            self.assertEqual((e["second_restaurant"], e["restaurant"]), (second, total - second), price)
            # pay: leg r1->r2 and r2->dropoff, 10 blocks each, the order alone on board: 100 + 100
            self.assertEqual(e["courier"], min(600 + 200, price - total), price)
            self.assertEqual(e["restaurant"] + e["second_restaurant"] + e["courier"] + e["platform"], price)
            self.assertEqual(s.summary()[1]["restaurant_total"], total)

    def test_one_restaurant_order_ledger_defaults(self):
        s = mk2()
        with fake_policy(greedy):
            a, _ = place(s, 100)
            s.report("c1", rep("picked_up", a, 700))
            s.report("c1", rep("delivered", a, 1000))
        e = s.ledger({"limit": 5})[1]["entries"][0]
        self.assertEqual((e["second_restaurant_id"], e["second_restaurant"], e["restaurant"]), (None, 0, 7000))

    def test_pay_on_board_from_either_pickup(self):
        # c1 capacity 2: order a (two restaurants) and order b; a's second pickup first, then b's pickup
        s = mk2((("c1", (0, 0), 2),), rests={"r1": (10, 0), "r2": (20, 0)})
        with fake_policy(greedy):
            a, _ = place(s, 100, second="r2")
            b, _ = place(s, 100, rid="r2", drop=(20, 10))
            self.assertEqual(s.couriers["c1"]["route"], [P(a), SP(a), D(a), P(b), D(b)])
            s.report("c1", rep("picked_up", a, 700))     # nothing aboard before it
            self.assertEqual(s.orders[a]["pay"], 0)
            s.report("c1", sec(a, 800))                  # a was on board for 10 blocks
            self.assertEqual(s.orders[a]["pay"], 100)
            s.report("c1", rep("delivered", a, 900))     # a alone on board, 10 blocks
            self.assertEqual(s.orders[a]["pay"], 200)
            self.assertEqual(s.orders[b]["pay"], 0)

    def test_eta_two_pickups(self):
        s = mk2()
        with fake_policy(greedy):
            a, body = place(s, 100, second="r2")
        # leaves (0,0) at 100: r1 after 200 s (300), waits to ready 700, r2 after 200 (900), dropoff after 200
        self.assertEqual(body["order"]["eta"], 1100)

    def test_doc_roundtrip_and_replay(self):
        s = mk2((("c1", (0, 0), 2),))
        i = State.from_doc(copy.deepcopy(s.to_doc()))
        with fake_policy(greedy):
            for call in (lambda: s.place_order("u1", order_body(100, second="r2")),
                         lambda: s.report("c1", rep("picked_up", "ord-0000001", 700)),
                         lambda: s.report("c1", sec("ord-0000001", 800))):
                _, _, d = call()
                i.apply_delta(copy.deepcopy(d))
        self.assertEqual(i.to_doc(), s.to_doc())
        self.assertEqual(State.from_doc(copy.deepcopy(s.to_doc())).to_doc(), s.to_doc())


# ------------------------------------------------------------------ offline
class Offline(unittest.TestCase):
    def test_idle_courier(self):
        s = mk2((("c1", (0, 0), 1), ("c2", (0, 0), 1)))
        with fake_policy(greedy):
            st, body, delta = s.report("c1", off(100))
        self.assertEqual(st, 200)
        self.assertTrue(body["courier"]["offline"])
        self.assertEqual(body["courier"]["status"], "idle")
        self.assertEqual((s.max_at, s.couriers["c1"]["last_report_at"]), (100, 100))
        self.assertFalse(s.get_courier("c2")[1]["offline"])
        self.assertEqual([c["offline"] for c in s.list_couriers()[1]["couriers"]], [True, False])

    def test_second_offline_wrong_state_and_stale(self):
        s = mk2((("c1", (0, 0), 1), ("c2", (0, 0), 1)))
        with fake_policy(greedy):
            s.report("c1", off(100))
            before = s.to_doc()
            self.assertEqual(err(s.report, "c1", off(100)), (409, "wrong_state"))
            self.assertEqual(err(s.report, "c1", off(200)), (409, "wrong_state"))
            s.tick({"at": 300})
            self.assertEqual(err(s.report, "c2", off(299)), (409, "stale_time"))      # never late
            # stale precedes wrong_state
            self.assertEqual(err(s.report, "c1", off(299)), (409, "stale_time"))
            self.assertEqual(s.report("c2", off(300))[0], 200)                        # at == highest is fine
        self.assertEqual(before["couriers"]["c1"], s.to_doc()["couriers"]["c1"])

    def test_never_dispatched(self):
        s = mk2((("c1", (0, 0), 3), ("c2", (0, 0), 1)))
        with fake_policy(greedy):
            s.report("c1", off(100))
            a, body = place(s, 150)          # greedy names c1 first: refused by the guard
            self.assertEqual(body["dispatches"], [])
            st, body, _ = s.tick({"at": 160})
        self.assertEqual(s.orders[a]["status"], "placed")      # greedy names c1 only while c1 has room
        with fake_policy(scripted(dispatches=[["c2", a]])):
            st, body, _ = s.tick({"at": 170})
        self.assertEqual(body["dispatches"], [{"courier_id": "c2", "order_id": a}])

    def test_unpicked_orders_go_back_placed(self):
        s = mk2((("c1", (0, 0), 3), ("c2", (0, 0), 1)))
        with fake_policy(scripted(dispatches=lambda v, e: [["c1", e["order"]["order_id"]]] if e["kind"] == "order" else [])):
            a, _ = place(s, 100)
            b, _ = place(s, 110)
            c, _ = place(s, 120)
            s.report("c1", rep("picked_up", a, 700))      # a picked up; b, c not
        with fake_policy(hold()):
            st, body, delta = s.report("c1", off(800))
        self.assertEqual(s.couriers["c1"]["order_ids"], [a])
        self.assertEqual(s.couriers["c1"]["route"], [D(a)])
        for x in (b, c):
            o = s.orders[x]
            self.assertEqual((o["status"], o["courier_id"], o["dispatched_at"]), ("placed", None, None))
            self.assertEqual(o["dispatch_log"], [["c1", 110 if x == b else 120, 800]])
        self.assertEqual(list(s.pending), [b, c])
        self.assertEqual(s.orders[a]["status"], "picked_up")
        self.assertEqual(s.couriers["c1"]["leave_at"], 800)
        # the courier finishes its route
        with fake_policy(greedy):
            st, body, _ = s.report("c1", rep("delivered", a, 900))
        self.assertEqual(st, 200)
        self.assertEqual(body["dispatches"], [])             # c1 is offline: never dispatched
        self.assertEqual(s.couriers["c1"]["delivered_count"], 1)

    def test_redispatch_to_another_courier_in_the_same_response(self):
        s = mk2((("c1", (0, 0), 2), ("c2", (0, 0), 1)))
        with fake_policy(scripted(dispatches=lambda v, e: [["c1", e["order"]["order_id"]]] if e["kind"] == "order" else [])):
            a, _ = place(s, 100)
        with fake_policy(scripted(dispatches=lambda v, e: [["c2", o] for o in e["returned"]])):
            st, body, _ = s.report("c1", off(200))
        self.assertEqual(body["dispatches"], [{"courier_id": "c2", "order_id": a}])
        o = s.orders[a]
        self.assertEqual((o["courier_id"], o["dispatched_at"]), ("c2", 200))
        self.assertEqual(o["dispatch_log"], [["c1", 100, 200], ["c2", 200, None]])
        self.assertEqual(s.couriers["c1"]["route"], [])
        self.assertIsNone(s.couriers["c1"]["leave_at"])
        check_state(s)

    def test_second_pickup_made_keeps_the_order(self):
        s = mk2((("c1", (0, 0), 2),))
        with fake_policy(greedy):
            a, _ = place(s, 100, second="r2")
            s.report("c1", rep("picked_up", a, 700))
        with fake_policy(hold()):
            s.report("c1", off(800))
        self.assertEqual((s.orders[a]["status"], s.orders[a]["courier_id"]), ("dispatched", "c1"))
        self.assertEqual(s.couriers["c1"]["route"], [SP(a), D(a)])

    def test_own_route_reordered_in_the_response_but_not_later(self):
        s = mk2((("c1", (0, 0), 3),))
        with fake_policy(greedy):
            a, _ = place(s, 100)
            b, _ = place(s, 100)
        setroute(self, s, "c1", [P(a), P(b), D(a), D(b)])
        with fake_policy(greedy):
            s.report("c1", rep("picked_up", a, 700))
            s.report("c1", rep("picked_up", b, 800))
        self.assertEqual(s.couriers["c1"]["route"], [D(a), D(b)])
        with fake_policy(scripted(routes={"c1": [D(b), D(a)]})):
            st, body, _ = s.report("c1", off(900))
        self.assertEqual(s.couriers["c1"]["route"], [D(b), D(a)])
        self.assertEqual(len(body["routes"]), 1)
        with fake_policy(scripted(routes={"c1": [D(a), D(b)]})):      # now on its way: first stop is fixed
            st, body, _ = s.tick({"at": 950})
        self.assertEqual(body["routes"], [])

    def test_offline_courier_not_chosen_by_overdue_guard(self):
        s = mk2((("c1", (0, 0), 1), ("c2", (0, 0), 1), ("c3", (0, 0), 1)))
        with fake_policy(hold()):
            s.report("c1", off(10))
            a, _ = place(s, 100)
            st, body, _ = s.tick({"at": s.orders[a]["promised_by"]})
        self.assertEqual(body["dispatches"], [{"courier_id": "c2", "order_id": a}])   # lowest id, c1 offline

    def test_overdue_lowest_courier_id_not_nearest(self):
        s = mk2((("c3", (10, 0), 1), ("c2", (40, 40), 1), ("c1", (80, 80), 1)))
        with fake_policy(hold()):
            a, _ = place(s, 100)
            st, body, _ = s.tick({"at": s.orders[a]["promised_by"]})
        self.assertEqual(body["dispatches"], [{"courier_id": "c1", "order_id": a}])

    def test_only_offline_courier_means_no_overdue_dispatch(self):
        s = mk2()
        with fake_policy(hold()):
            s.report("c1", off(10))
            a, _ = place(s, 100)
            st, body, _ = s.tick({"at": s.orders[a]["promised_by"] + 100})
        self.assertEqual(body["dispatches"], [])
        self.assertEqual(s.orders[a]["status"], "placed")

    def test_offline_clears_the_undo_record(self):
        s = mk2()
        with fake_policy(greedy):
            a, _ = place(s, 100)
            s.report("c1", rep("picked_up", a, 700))
            s.report("c1", off(710))
        self.assertEqual(err(s.report, "c1", undo(a, 720)), (409, "wrong_state"))

    def test_offline_plans_keep_only_held_orders(self):
        s = mk2((("c1", (0, 0), 2), ("c2", (0, 0), 1)))
        with fake_policy(hold()):
            a, _ = place(s, 100)
        with fake_policy(scripted(plans=lambda v, e: {"c1": [P(a), D(a)]})):
            s.report("c1", off(200))
        self.assertEqual(s.plans, {})

    def test_replay_and_roundtrip(self):
        s = mk2((("c1", (0, 0), 3), ("c2", (0, 0), 1)))
        i = State.from_doc(copy.deepcopy(s.to_doc()))
        with fake_policy(greedy):
            for call in (lambda: s.place_order("u1", order_body(100)), lambda: s.place_order("u1", order_body(110)),
                         lambda: s.report("c1", off(200)), lambda: s.tick({"at": 300})):
                _, _, d = call()
                i.apply_delta(copy.deepcopy(d))
        self.assertEqual(i.to_doc(), s.to_doc())
        self.assertEqual(State.from_doc(copy.deepcopy(s.to_doc())).to_doc(), s.to_doc())
        self.assertEqual(list(i.pending), list(s.pending))


# ------------------------------------------------------------------ undo
class Undo(unittest.TestCase):
    def test_refusal_table(self):
        s = mk2((("c1", (0, 0), 2), ("c2", (0, 0), 1)))
        with fake_policy(greedy):
            a, _ = place(s, 100)
            # no report yet
            self.assertEqual(err(s.report, "c1", undo(a, 150)), (409, "wrong_state"))
            self.assertEqual(err(s.report, "c1", undo("ord-nope", 150)), (409, "wrong_state"))
            s.report("c1", rep("picked_up", a, 700))
            # stale first, then wrong_order
            self.assertEqual(err(s.report, "c1", undo(a, 699)), (409, "stale_time"))
            self.assertEqual(err(s.report, "c1", undo("ord-9999999", 700)), (409, "wrong_order"))
            self.assertEqual(err(s.report, "c1", undo("", 700)), (409, "wrong_order"))
            s.tick({"at": 750})
            self.assertEqual(err(s.report, "c1", undo(a, 749)), (409, "stale_time"))
            # an unknown courier id is the server's 404; another courier has no report at all
            self.assertEqual(err(s.report, "c2", undo(a, 760)), (409, "wrong_state"))
            st, _, _ = s.report("c1", undo(a, 750))
            self.assertEqual(st, 200)
            # after an undo: wrong_state (R4-2)
            self.assertEqual(err(s.report, "c1", undo(a, 760)), (409, "wrong_state"))
            s.report("c1", rep("picked_up", a, 800))
            s.report("c1", off(810))
            self.assertEqual(err(s.report, "c1", undo(a, 820)), (409, "wrong_state"))

    def test_refusal_changes_nothing(self):
        s = mk2()
        with fake_policy(greedy):
            a, _ = place(s, 100)
            s.report("c1", rep("picked_up", a, 700))
            before = s.to_doc()
            for call in (lambda: s.report("c1", undo("ord-9999999", 800)), lambda: s.report("c1", undo(a, 600))):
                err(call)
        self.assertEqual(s.to_doc(), before)

    def test_undo_pickup(self):
        s = mk2((("c1", (0, 0), 2),))
        with fake_policy(greedy):
            a, _ = place(s, 100)
            s.report("c1", rep("picked_up", a, 700))
            self.assertEqual(s.couriers["c1"]["location"], {"x": 10, "y": 0})
            st, body, delta = s.report("c1", undo(a, 750))
        o = s.orders[a]
        self.assertEqual((st, o["picked_up_at"], o["status"], o["courier_id"]), (200, None, "dispatched", "c1"))
        self.assertEqual(s.couriers["c1"]["route"], [P(a), D(a)])
        self.assertEqual(s.couriers["c1"]["location"], {"x": 0, "y": 0})
        self.assertEqual((s.couriers["c1"]["leave_at"], s.couriers["c1"]["last_report_at"], s.max_at), (750, 750, 750))
        self.assertEqual(body["courier"]["status"], "to_pickup")
        self.assertEqual(body["courier"]["order_id"], a)
        self.assertIsNone(s.couriers["c1"]["undo"])
        # eta: sets out for the pickup at 750 from (0,0): 200 s -> 950; then 20 blocks later
        self.assertEqual(s.get_order(a)[1]["eta"], 950 + 400)
        # the report can be made again
        with fake_policy(greedy):
            self.assertEqual(s.report("c1", rep("picked_up", a, 900))[0], 200)

    def test_undo_pay_taken_off_and_orders_dispatched_since_go_back(self):
        s = mk2((("c1", (0, 0), 3),))
        with fake_policy(scripted(dispatches=lambda v, e: [["c1", e["order"]["order_id"]]] if e["kind"] == "order" else [])):
            a, _ = place(s, 100)
            b, _ = place(s, 100)
        setroute(self, s, "c1", [P(a), P(b), D(a), D(b)])
        with fake_policy(hold()):
            s.report("c1", rep("picked_up", a, 700))       # leg to r1: nothing aboard
            s.report("c1", rep("picked_up", b, 710))       # a aboard for 0 blocks
        # now b's report is the last; dispatch c after it, then a pending d
        with fake_policy(hold()):
            c, _ = place(s, 720)
            d, _ = place(s, 725)
        with fake_policy(scripted(dispatches=lambda v, e: [["c1", c]] if e["kind"] == "tick" else [])):
            s.tick({"at": 730})
        self.assertEqual(s.couriers["c1"]["undo"]["since"], [c])
        before_pay = {x: s.orders[x]["pay"] for x in (a, b)}
        with fake_policy(hold()):
            st, body, _ = s.report("c1", undo(b, 740))
        self.assertEqual(s.orders[c]["status"], "placed")
        self.assertEqual(s.orders[c]["dispatch_log"], [["c1", 730, 740]])
        self.assertEqual(s.couriers["c1"]["order_ids"], [a, b])
        self.assertEqual(s.couriers["c1"]["route"][0], P(b))
        self.assertEqual({x: s.orders[x]["pay"] for x in (a, b)}, before_pay)
        self.assertEqual(list(s.pending), [c, d])
        self.assertEqual(s.orders[b]["picked_up_at"], None)
        check_state(s)

    def test_undo_pay_leg_shared(self):
        # a and b aboard, deliver a (leg of 10 blocks shared by two), then undo: both pays back
        s = mk2((("c1", (0, 0), 2),), rests={"r1": (10, 0), "r2": (10, 0)})
        with fake_policy(greedy):
            a, _ = place(s, 100, drop=(20, 0))
            b, _ = place(s, 100, rid="r2", drop=(10, 10))
            setroute(self, s, "c1", [P(a), P(b), D(a), D(b)])
            s.report("c1", rep("picked_up", a, 700))
            s.report("c1", rep("picked_up", b, 700))
            pays = {a: s.orders[a]["pay"], b: s.orders[b]["pay"]}
            s.report("c1", rep("delivered", a, 800))        # leg (10,0) -> (20,0): 10 blocks, two aboard
            self.assertEqual((s.orders[a]["pay"], s.orders[b]["pay"]), (50, 50))
            s.report("c1", undo(a, 800))
        self.assertEqual({a: s.orders[a]["pay"], b: s.orders[b]["pay"]}, pays)
        self.assertEqual(s.couriers["c1"]["location"], {"x": 10, "y": 0})

    def test_undo_delivered(self):
        s = mk2((("c1", (0, 0), 2), ("c2", (0, 0), 1)))
        with fake_policy(greedy):
            x, _ = place(s, 100)                     # c1
            a, _ = place(s, 100, drop=(30, 10))      # c1 (capacity 2)
            y, _ = place(s, 100)                     # c2
            setroute(self, s, "c1", [P(x), P(a), D(x), D(a)])
            s.report("c1", rep("picked_up", x, 700))
            s.report("c1", rep("picked_up", a, 700))
            s.report("c1", rep("delivered", x, 800))          # ledger [x]
            s.report("c2", rep("picked_up", y, 810))
            s.report("c2", rep("delivered", y, 900))          # ledger [x, y]
            # c1's last report is x's delivery... deliver a too, then undo it
            s.report("c1", rep("delivered", a, 950))          # ledger [x, y, a]
            self.assertEqual([e["order_id"] for e in s.ledger({"limit": 10})[1]["entries"]], [x, y, a])
            pay_a = s.orders[a]["pay"]
            st, body, _ = s.report("c1", undo(a, 960))
        self.assertEqual(st, 200)
        o = s.orders[a]
        self.assertEqual((o["status"], o["delivered_at"], o["courier_id"]), ("picked_up", None, "c1"))
        self.assertEqual([e["order_id"] for e in s.ledger({"limit": 10})[1]["entries"]], [x, y])
        self.assertEqual(s.couriers["c1"]["delivered_count"], 1)
        self.assertEqual(s.couriers["c1"]["order_ids"], [a])
        self.assertEqual(s.couriers["c1"]["route"], [D(a)])
        self.assertEqual(s.couriers["c1"]["location"], {"x": 30, "y": 0})   # where x's delivery left it
        self.assertEqual(s.summary()[1]["delivered"], 2)
        self.assertEqual(s.ledger_idx, {x: 0, y: 1})
        self.assertEqual(o["pay"], pay_a - 100)      # its own 10 blocks alone on board were taken off
        # value as undelivered: not late yet -> 0 for it
        with fake_policy(greedy):
            s.report("c1", rep("delivered", a, 970))           # delivered again: ledger last
        self.assertEqual([e["order_id"] for e in s.ledger({"limit": 10})[1]["entries"]], [x, y, a])
        check_state(s)

    def test_undo_delivered_value_counts_as_undelivered(self):
        s = mk2()
        with fake_policy(greedy):
            a, _ = place(s, 100)
            s.report("c1", rep("picked_up", a, 700))
            s.report("c1", rep("delivered", a, 900))
            self.assertEqual(s.summary()[1]["value"], 10000)
            late = s.orders[a]["promised_by"] + 2000
            s.tick({"at": late})
            s.report("c1", rep("picked_up", a, late)) if False else None
        # undo is allowed only right after: c1's last report is the delivery
        with fake_policy(hold()):
            s.report("c1", undo(a, late))
        self.assertEqual(s.summary()[1]["value"], -5000)       # not delivered, past promised_by + 1800
        self.assertEqual(s.summary()[1]["delivered"], 0)

    def test_undo_second_pickup(self):
        s = mk2((("c1", (0, 0), 2),))
        with fake_policy(greedy):
            a, _ = place(s, 100, second="r2")
            s.report("c1", rep("picked_up", a, 700))
            s.report("c1", sec(a, 800))
            self.assertEqual(s.orders[a]["status"], "picked_up")
            self.assertEqual(s.orders[a]["pay"], 100)
            s.report("c1", undo(a, 810))
        o = s.orders[a]
        self.assertEqual((o["status"], o["second_picked_up_at"], o["picked_up_at"], o["pay"]), ("dispatched", None, 700, 0))
        self.assertEqual(s.couriers["c1"]["route"], [SP(a), D(a)])
        self.assertEqual(s.couriers["c1"]["location"], {"x": 10, "y": 0})

    def test_undo_first_pickup_of_two_after_second_made(self):
        s = mk2((("c1", (0, 0), 2),))
        with fake_policy(scripted(dispatches=lambda v, e: [["c1", e["order"]["order_id"]]] if e["kind"] == "order" else [],
                                  routes=lambda v, e: {"c1": [SP("ord-0000001"), P("ord-0000001"), D("ord-0000001")]}
                                  if e["kind"] == "order" else {})):
            a, _ = place(s, 100, second="r2")
        with fake_policy(greedy):
            s.report("c1", sec(a, 700))
            s.report("c1", rep("picked_up", a, 800))
            s.report("c1", undo(a, 810))
        o = s.orders[a]
        self.assertEqual((o["status"], o["picked_up_at"], o["second_picked_up_at"]), ("dispatched", None, 700))
        self.assertEqual(s.couriers["c1"]["route"], [P(a), D(a)])
        self.assertEqual(s.couriers["c1"]["location"], {"x": 20, "y": 0})

    def test_route_starts_with_the_stop_in_the_undo_response_and_after(self):
        s = mk2((("c1", (0, 0), 3),))
        with fake_policy(greedy):
            a, _ = place(s, 100)
            b, _ = place(s, 100)
            s.report("c1", rep("picked_up", a, 700))
        for first in ([P(b), P(a), D(a), D(b)], [D(a), P(a), P(b), D(b)]):
            pass
        with fake_policy(scripted(routes={"c1": [P(b), D(b), P(a), D(a)]})):      # does not start with the stop
            st, body, _ = s.report("c1", undo(a, 710))
        self.assertEqual(body["routes"], [])
        self.assertEqual(s.couriers["c1"]["route"][0], P(a))
        with fake_policy(scripted(routes={"c1": [P(a), P(b), D(b), D(a)]})):      # starts with it: allowed
            st, body, _ = s.tick({"at": 720})
        self.assertEqual(len(body["routes"]), 1)
        self.assertEqual(s.couriers["c1"]["route"], [P(a), P(b), D(b), D(a)])
        with fake_policy(scripted(routes={"c1": [P(b), P(a), D(b), D(a)]})):      # until it is reported
            st, body, _ = s.tick({"at": 730})
        self.assertEqual(body["routes"], [])

    def test_undo_delta_replay_and_roundtrip(self):
        s = mk2((("c1", (0, 0), 2), ("c2", (0, 0), 1)))
        i = State.from_doc(copy.deepcopy(s.to_doc()))
        with fake_policy(greedy):
            for call in (lambda: s.place_order("u1", order_body(100)), lambda: s.place_order("u1", order_body(100)),
                         lambda: s.report("c1", rep("picked_up", "ord-0000001", 700)),
                         lambda: s.report("c1", rep("delivered", "ord-0000001", 800)),
                         lambda: s.place_order("u1", order_body(810)),
                         lambda: s.report("c1", undo("ord-0000001", 820)),
                         lambda: s.report("c1", rep("delivered", "ord-0000001", 830))):
                _, _, d = call()
                i.apply_delta(copy.deepcopy(d))
                self.assertEqual(i.to_doc(), s.to_doc())
                self.assertEqual(State.from_doc(copy.deepcopy(s.to_doc())).to_doc(), s.to_doc())

    def test_from_doc_rejects_bad_undo_and_v4_fields(self):
        s = mk2((("c1", (0, 0), 2),))
        with fake_policy(greedy):
            a, _ = place(s, 100, second="r2")
            s.report("c1", rep("picked_up", a, 700))
        base = s.to_doc()

        def bad(f):
            d = copy.deepcopy(base)
            f(d)
            with self.assertRaises(ValueError):
                State.from_doc(d)

        State.from_doc(copy.deepcopy(base))
        bad(lambda d: d["couriers"]["c1"]["undo"].__setitem__("event", "dropoff"))
        bad(lambda d: d["couriers"]["c1"]["undo"].__setitem__("order_id", "nope"))
        bad(lambda d: d["couriers"]["c1"]["undo"].__setitem__("since", ["nope"]))
        bad(lambda d: d["couriers"]["c1"]["undo"].pop("pay"))
        bad(lambda d: d["couriers"]["c1"].pop("undo"))
        bad(lambda d: d["couriers"]["c1"].pop("offline"))
        bad(lambda d: d["couriers"]["c1"].__setitem__("offline", 1))
        bad(lambda d: d["orders"][0].pop("dispatch_log"))
        bad(lambda d: d["orders"][0].__setitem__("dispatch_log", []))
        bad(lambda d: d["orders"][0].__setitem__("second_ready_at", 5))
        bad(lambda d: d["orders"][0].__setitem__("second_restaurant_id", "r1"))
        bad(lambda d: d["orders"][0].__setitem__("second_picked_up_at", 5))   # status dispatched but both made
        bad(lambda d: d["orders"][0].__setitem__("cancelled_at", 5))
        bad(lambda d: d["orders"][0].__setitem__("promised_by", d["orders"][0]["promised_by"] + 1))
        bad(lambda d: d["orders"][0].__setitem__("status", "cancelled"))
        bad(lambda d: d["couriers"]["c1"]["route"].pop(1))


# ------------------------------------------------------------------ guards
class Guards(unittest.TestCase):
    def test_dispatch_names_only_placed_orders(self):
        s = mk2((("c1", (0, 0), 3), ("c2", (0, 0), 3)))
        with fake_policy(greedy):
            a, _ = place(s, 100)
            b, _ = place(s, 100)
            cancel_target, _ = place(s, 100)
        with fake_policy(hold()):
            c, _ = place(s, 200)
            cancel(s, c, 210)
        for order in (a, c):  # a is dispatched, c is cancelled
            with fake_policy(scripted(dispatches=[["c2", order]])):
                st, body, _ = s.tick({"at": 300})
            self.assertEqual(body["dispatches"], [], order)

    def test_dispatch_guard_cells(self):
        # (offline, on shift, room, order placed) -> dispatched?
        for offline in (False, True):
            for shift in (None, {"start": 0, "end": 50}):
                for cap in (1, 2):
                    s = mk2((("c1", (0, 0), cap), ("c2", (0, 0), 1)), shifts={"c1": shift} if shift else None)
                    with fake_policy(hold()):
                        if offline:
                            s.report("c1", off(100))
                        x, _ = place(s, 100)
                        y, _ = place(s, 100)
                    with fake_policy(scripted(dispatches=[["c1", x], ["c1", y]])):
                        st, body, _ = s.tick({"at": 120})
                    n = 0 if offline or shift else cap
                    self.assertEqual(len(body["dispatches"]), min(n, 2), (offline, shift, cap))

    def test_overdue_guard_excludes_cancelled_off_shift_offline_and_busy(self):
        s = mk2((("c1", (0, 0), 1), ("c2", (0, 0), 1), ("c3", (0, 0), 1), ("c4", (0, 0), 1)),
                shifts={"c2": {"start": 5000, "end": 9000}})
        with fake_policy(hold()):
            s.report("c1", off(10))
            a, _ = place(s, 100)
            b, _ = place(s, 100)
            cancel(s, b, 150)
            st, body, _ = s.tick({"at": s.orders[a]["promised_by"]})
        # c1 offline, c2 off shift, b cancelled: c3 takes a
        self.assertEqual(body["dispatches"], [{"courier_id": "c3", "order_id": a}])

    def test_route_guard_second_pickup_stops(self):
        s = mk2((("c1", (0, 0), 2),))
        with fake_policy(greedy):
            a, _ = place(s, 100, second="r2")
            b, _ = place(s, 100)
        ok = [P(b), D(b), P(a), SP(a), D(a)]
        for route in ([P(a), D(a), P(b), D(b)], [P(a), SP(a), D(a), P(b)], [P(a), SP(a), D(a), P(b), D(b), D(b)],
                      [P(b), D(b), P(a), D(a), SP(a)], "nope", None, [{"order_id": a, "action": "teleport"}]):
            with fake_policy(scripted(routes={"c1": route})):
                st, body, _ = s.tick({"at": 200})
            self.assertEqual(body["routes"], [], route)
        with fake_policy(scripted(routes={"c1": [P(a), P(b), SP(a), D(a), D(b)]})):    # keeps the first stop: allowed
            st, body, _ = s.tick({"at": 300})
        self.assertEqual(len(body["routes"]), 1)
        self.assertEqual(s.couriers["c1"]["route"], [P(a), P(b), SP(a), D(a), D(b)])


# ------------------------------------------------------------------ a whole day
def run_day4(seed, couriers=6, orders=70):
    rnd = random.Random(seed)
    cs = tuple(("c%d" % i, (rnd.randrange(0, 60), rnd.randrange(0, 60)), rnd.randint(1, 3)) for i in range(couriers))
    shifts = {}
    for cid, _, _ in cs:
        if rnd.random() < 0.4:
            a = rnd.randrange(0, 6000)
            shifts[cid] = {"start": a, "end": a + rnd.randrange(8000, 30000)}
    table, f = [{"from": 0, "seconds_per_block": rnd.choice([10, 20, 40])}], 0
    for _ in range(rnd.randrange(0, 4)):
        f += rnd.randrange(500, 8000)
        table.append({"from": f, "seconds_per_block": rnd.choice([5, 10, 20, 60])})
    s = mk(cs, rests={"r1": (10, 12), "r2": (50, 40), "r3": (30, 30)}, traffic=table, shifts=shifts)
    heap, deltas, seq = [], [], 0
    gen = {cid: 0 for cid, _, _ in cs}
    for i in range(orders):
        heapq.heappush(heap, (rnd.randrange(0, 12000), 1, i, "order", None))
    for t in range(0, 40000, 90):
        heapq.heappush(heap, (t, 2, t, "tick", None))
    for i in range(orders // 4):
        heapq.heappush(heap, (rnd.randrange(0, 20000), 1, 1000 + i, "cancel", None))
    for i in range(couriers // 2):
        heapq.heappush(heap, (rnd.randrange(3000, 30000), 1, 2000 + i, "offline", "c%d" % rnd.randrange(couriers)))
    seen = {"undo": 0, "offline": 0, "cancel": 0, "second": 0, "late": 0}
    waiting = {}
    ids = []

    def policy(view, event, deadline):
        pend = list(view["pending"]) + ([event["order"]["order_id"]] if event["kind"] == "order" else [])
        room = {cid: c["capacity"] - len(c["order_ids"]) for cid, c in view["couriers"].items()}
        ds = []
        for oid in pend:
            cands = [cid for cid in sorted(room) if room[cid] > 0]
            if cands and rnd.random() < 0.85:
                cid = rnd.choice(cands)
                room[cid] -= 1
                ds.append([cid, oid])
        routes = {}
        if rnd.random() < 0.3:
            for cid, c in view["couriers"].items():
                if rnd.random() < 0.3:
                    held = list(c["order_ids"]) + [o for d_c, o in ds if d_c == cid]
                    out = []
                    for oid in held:
                        o = view["orders"].get(oid)
                        if o is None:
                            continue
                        steps = []
                        if not o["picked_up"] if oid in view["orders"] else True:
                            steps.append("pickup")
                        if o.get("second_restaurant_id") and not o["second_picked_up"]:
                            steps.append("second_pickup")
                        rnd.shuffle(steps)
                        out += [(oid, a) for a in steps] + [(oid, "dropoff")]
                    # random interleaving that keeps the dropoff after the pickups of its order
                    routes[cid] = [S(o, a) for o, a in out]
                    if rnd.random() < 0.5:
                        rnd.shuffle(routes[cid])        # often invalid: the guard must refuse it
        return {"accept": rnd.random() < 0.95, "plans": {}, "dispatches": ds, "routes": routes}

    with mock.patch.object(domain, "_select", lambda: ("optx", types.SimpleNamespace(decide=policy))):
        while heap:
            key, _, _, kind, arg = heapq.heappop(heap)
            before_max = s.max_at
            before_off = {cid: c["offline"] for cid, c in s.couriers.items()}
            own = None
            try:
                if kind == "order":
                    rid = rnd.choice(["r1", "r2", "r3"])
                    two = rnd.random() < 0.3
                    secnd = rnd.choice([x for x in ("r1", "r2", "r3") if x != rid]) if two else None
                    sf = key + 600 + rnd.randrange(0, 3000) if rnd.random() < 0.2 else None
                    st, body, delta = s.place_order("u1", order_body(
                        max(key, s.max_at), rid=rid, price=rnd.randrange(1000, 20000),
                        drop=(rnd.randrange(80), rnd.randrange(80)), scheduled_for=sf, second=secnd)
                        if sf is None else order_body(max(key, s.max_at), rid=rid, price=rnd.randrange(1000, 20000),
                                                      drop=(rnd.randrange(80), rnd.randrange(80)),
                                                      scheduled_for=max(key, s.max_at) + 600 + rnd.randrange(0, 3000),
                                                      second=secnd))
                    ids.append(body["order"]["order_id"])
                    seen["second"] += two
                elif kind == "tick":
                    st, body, delta = s.tick({"at": max(key, s.max_at)})
                elif kind == "cancel":
                    pend = [x for x in s.pending]
                    if not pend:
                        continue
                    st, body, delta = cancel(s, rnd.choice(pend), max(key, s.max_at))
                    seen["cancel"] += 1
                elif kind == "offline":
                    cid = arg
                    c = s.couriers[cid]
                    if c["offline"] or (c["route"] and c["undo"] is None):
                        continue
                    own = cid
                    st, body, delta = s.report(cid, off(max(key, s.max_at)))
                    gen[cid] += 1
                    waiting.pop(cid, None)
                    seen["offline"] += 1
                elif kind == "undo":
                    cid, oid = arg
                    c = s.couriers[cid]
                    if c["undo"] is None or c["undo"]["order_id"] != oid:
                        continue
                    st, body, delta = s.report(cid, undo(oid, max(key, s.max_at)))
                    gen[cid] += 1
                    waiting.pop(cid, None)
                    seen["undo"] += 1
                else:
                    cid, ev, oid, at, g = arg
                    if g != gen[cid]:
                        continue
                    own = cid
                    waiting.pop(cid, None)
                    seen["late"] += at < s.max_at
                    st, body, delta = s.report(cid, validate.report({"event": ev, "order_id": oid, "at": at}))
            except ApiError as e:
                assert kind in ("order", "cancel") and e.code in ("no_capacity", "too_late", "stale_time"), (kind, e.code, e.message)
                continue
            deltas.append(delta)
            check_state(s)
            assert s.max_at >= before_max
            for d in body["dispatches"]:
                c = s.couriers[d["courier_id"]]
                assert not c["offline"] and domain._on_shift(c, s.max_at)
                assert s.orders[d["order_id"]]["dispatched_at"] == s.max_at
            for cid, was in before_off.items():
                assert not was or s.couriers[cid]["offline"], "offline is for the rest of the day"
            for o in s.list_orders({"limit": 200})[1]["orders"]:
                if o["status"] in ("dispatched", "picked_up"):
                    assert o["eta"] is not None and o["eta"] >= s.max_at, o
                else:
                    assert o["eta"] is None
            if len(deltas) % 40 == 0:
                assert State.from_doc(copy.deepcopy(s.to_doc())).to_doc() == s.to_doc()
            # courier apps
            for cid, c in s.couriers.items():
                if c["route"] and cid not in waiting:
                    stop = c["route"][0]
                    o = s.orders[stop["order_id"]]
                    if stop["action"] == "pickup":
                        dest = s.restaurants[o["restaurant_id"]]
                        ready = o["ready_at"]
                    elif stop["action"] == "second_pickup":
                        dest = s.restaurants[o["second_restaurant_id"]]
                        ready = o["second_ready_at"]
                    else:
                        dest, ready = o["dropoff"], 0
                    arrive = max(c["leave_at"] + traffic.travel(c["location"], dest, c["leave_at"], table), ready)
                    waiting[cid] = 1
                    ev = {"pickup": "picked_up", "second_pickup": "second_picked_up", "dropoff": "delivered"}[stop["action"]]
                    heapq.heappush(heap, (max(arrive, key) + rnd.choice([0, 0, 60, 900]), 0, seq, "report",
                                          (cid, ev, stop["order_id"], arrive, gen[cid])))
                    seq += 1
            if kind == "report" and rnd.random() < 0.12:
                heapq.heappush(heap, (key, 0, seq, "undo", (own, arg[2])))
                seq += 1
            if kind == "report" and rnd.random() < 0.05:
                heapq.heappush(heap, (key, 0, seq, "offline", own))
                seq += 1
    return s, deltas, seen


class Day4(unittest.TestCase):
    def test_days(self):
        total = {"undo": 0, "offline": 0, "cancel": 0, "second": 0, "late": 0}
        for seed in range(1, 9):
            s, deltas, seen = run_day4(seed)
            for k in total:
                total[k] += seen[k]
            i = State.from_doc(copy.deepcopy(_empty_like(s)))
            for d in deltas:
                i.apply_delta(copy.deepcopy(d))
            self.assertEqual(i.to_doc(), s.to_doc(), seed)
            self.assertEqual(list(i.pending), list(s.pending), seed)
            self.assertEqual(State.from_doc(copy.deepcopy(s.to_doc())).to_doc(), s.to_doc(), seed)
            self.assertGreater(sum(1 for o in s.orders.values() if o["status"] == "delivered"), 0, seed)
        for k, v in total.items():
            self.assertGreater(v, 0, "the day never exercised " + k)


def _empty_like(s):
    doc = s.to_doc()
    doc["orders"], doc["ledger"], doc["plans"], doc["max_at"], doc["next_seq"] = [], [], {}, 0, 1
    for c in doc["couriers"].values():
        c["order_ids"], c["route"], c["leave_at"], c["delivered_count"], c["last_report_at"] = [], [], None, 0, None
        c["undo"], c["offline"] = None, False
    return doc


if __name__ == "__main__":
    unittest.main()
