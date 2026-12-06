import copy
import unittest

from app import validate
from app.domain import ApiError

RESTS = {"r1": {}}
LOC = {"x": 1, "y": 2}


def raises(fn, *a):
    try:
        fn(*a)
    except ApiError as e:
        return e.status, e.code
    return None


def good_reset():
    return {"restaurants": [{"restaurant_id": "r1", "location": dict(LOC), "prep_seconds": 600}],
            "couriers": [{"courier_id": "c1", "location": dict(LOC), "token": "tc"}],
            "customers": [{"customer_id": "u1", "token": "tu"}], "ops_token": "to"}


def mutate(base, path, value):
    b = copy.deepcopy(base)
    cur = b
    for p in path[:-1]:
        cur = cur[p]
    if value is KeyError:
        del cur[path[-1]]
    else:
        cur[path[-1]] = value
    return b


BAD = (422, "validation_failed")


class Reset(unittest.TestCase):
    def test_good(self):
        out = validate.reset(good_reset())
        self.assertEqual(out["ops_token"], "to")
        self.assertEqual(validate.reset({"restaurants": [], "couriers": [], "customers": [], "ops_token": "x"})["couriers"], [])

    def test_table(self):
        g = good_reset()
        cases = []
        for top in ("restaurants", "couriers", "customers", "ops_token"):
            cases.append(mutate(g, [top], KeyError))
        cases.append(dict(g, extra=1))
        for top in ("restaurants", "couriers", "customers"):
            cases.append(mutate(g, [top], {}))
            cases.append(mutate(g, [top], [1]))
            cases.append(mutate(g, [top, 0, "bogus"], 1))
        cases.append(mutate(g, ["ops_token"], ""))
        cases.append(mutate(g, ["ops_token"], 5))
        cases.append(mutate(g, ["ops_token"], "tc"))  # token clash with a courier
        cases.append(mutate(g, ["customers", 0, "token"], "tc"))
        cases.append(mutate(g, ["couriers", 0, "token"], ""))
        cases.append(mutate(g, ["couriers", 0, "courier_id"], ""))
        cases.append(mutate(g, ["couriers", 0, "courier_id"], 3))
        cases.append(mutate(g, ["customers", 0, "customer_id"], None))
        cases.append(mutate(g, ["restaurants", 0, "restaurant_id"], ""))
        for path in (["restaurants", 0, "prep_seconds"],):
            for v in (-1, 1.5, "6", True, None, KeyError):
                cases.append(mutate(g, path, v))
        for lp in (["restaurants", 0, "location"], ["couriers", 0, "location"]):
            for v in ({"x": 400, "y": 0}, {"x": 0, "y": -1}, {"x": 1.0, "y": 0}, {"x": True, "y": 0}, {"x": 0},
                      {"x": 0, "y": 0, "z": 0}, [0, 0], None, "a"):
                cases.append(mutate(g, lp, v))
        dup = copy.deepcopy(g)
        dup["restaurants"].append(dup["restaurants"][0])
        cases.append(dup)
        dup = copy.deepcopy(g)
        dup["couriers"].append(dict(dup["couriers"][0], token="other"))
        cases.append(dup)
        dup = copy.deepcopy(g)
        dup["customers"].append(dict(dup["customers"][0], token="other"))
        cases.append(dup)
        cases += [None, [], "x", 3]
        for i, c in enumerate(cases):
            self.assertEqual(raises(validate.reset, c), BAD, "case %d: %r" % (i, c))

    def test_bounds_ok(self):
        g = good_reset()
        g["restaurants"][0]["location"] = {"x": 399, "y": 0}
        g["restaurants"][0]["prep_seconds"] = 0
        validate.reset(g)


class Capacity(unittest.TestCase):
    def test_default_and_bounds(self):
        g = good_reset()
        self.assertEqual(validate.reset(g)["couriers"][0]["capacity"], 1)
        for cap in (1, 2, 3, 4):
            g["couriers"][0]["capacity"] = cap
            self.assertEqual(validate.reset(g)["couriers"][0]["capacity"], cap)

    def test_table(self):
        g = good_reset()
        for v in (0, 5, -1, 2.0, "2", True, False, None, [2]):
            self.assertEqual(raises(validate.reset, mutate(g, ["couriers", 0, "capacity"], v)), BAD, repr(v))
        self.assertEqual(raises(validate.reset, mutate(g, ["couriers", 0, "bogus"], 1)), BAD)


def good_order():
    return {"restaurant_id": "r1", "dropoff": {"x": 30, "y": 18}, "price": 8400, "at": 3605}


class Order(unittest.TestCase):
    def test_good_and_bounds(self):
        o = validate.order(good_order(), RESTS)
        self.assertEqual(o["price"], 8400)
        for price in (1000, 100000):
            validate.order(dict(good_order(), price=price), RESTS)
        validate.order(dict(good_order(), at=0), RESTS)

    def test_table(self):
        g = good_order()
        cases = [dict(g, extra=1), None, [], "x"]
        for k in g:
            cases.append(mutate(g, [k], KeyError))
        for v in (999, 100001, 0, -5, 8400.0, "8400", True, None):
            cases.append(dict(g, price=v))
        for v in (-1, 1.5, "1", True, None):
            cases.append(dict(g, at=v))
        for v in ("nope", "", 1, None, ["r1"]):
            cases.append(dict(g, restaurant_id=v))
        for v in ({"x": 400, "y": 0}, {"x": 0, "y": -1}, {"x": 1}, {"x": 1, "y": 1, "z": 1}, None, [1, 2], {"x": "1", "y": 1}):
            cases.append(dict(g, dropoff=v))
        for i, c in enumerate(cases):
            self.assertEqual(raises(validate.order, c, RESTS), BAD, "case %d: %r" % (i, c))


class Report(unittest.TestCase):
    def test_good(self):
        for ev in ("picked_up", "delivered"):
            self.assertEqual(validate.report({"event": ev, "order_id": "o", "at": 0}), {"event": ev, "order_id": "o", "at": 0})

    def test_table(self):
        g = {"event": "picked_up", "order_id": "o", "at": 5}
        cases = [dict(g, extra=1), None, []]
        for k in g:
            cases.append(mutate(g, [k], KeyError))
        for v in ("dispatched", "", "PICKED_UP", 1, None, ["delivered"]):
            cases.append(dict(g, event=v))
        for v in (1, None, ["o"], {}):
            cases.append(dict(g, order_id=v))
        for v in (-1, 2.0, "5", True, None):
            cases.append(dict(g, at=v))
        for i, c in enumerate(cases):
            self.assertEqual(raises(validate.report, c), BAD, "case %d: %r" % (i, c))


class Tick(unittest.TestCase):
    def test_table(self):
        self.assertEqual(validate.tick({"at": 0}), {"at": 0})
        for i, c in enumerate([{}, {"at": -1}, {"at": 1.5}, {"at": "1"}, {"at": True}, {"at": 1, "x": 1}, None, [1]]):
            self.assertEqual(raises(validate.tick, c), BAD, "case %d" % i)


class Key(unittest.TestCase):
    def test_table(self):
        validate.idempotency_key("a")
        validate.idempotency_key("k" * 200)
        for v in (None, "", "k" * 201, 5):
            self.assertEqual(raises(validate.idempotency_key, v), BAD)


class Queries(unittest.TestCase):
    def test_orders_good(self):
        known = {"o1"}
        self.assertEqual(validate.orders_query({}, known), {"status": None, "limit": 50, "after": None})
        self.assertEqual(validate.orders_query({"status": "delivered", "limit": "200", "after": "o1"}, known),
                         {"status": "delivered", "limit": 200, "after": "o1"})
        self.assertEqual(validate.orders_query({"limit": "1"}, lambda x: x == "o1")["limit"], 1)
        self.assertEqual(validate.orders_query({"limit": ["7"]}, known)["limit"], 7)
        for s in validate.STATUSES:
            validate.orders_query({"status": s}, known)

    def test_orders_table(self):
        known = {"o1"}
        cases = [{"status": s} for s in ("", "Placed", "done", "placed ", "x")]
        cases += [{"limit": s} for s in ("0", "201", "-1", "abc", "", "1.5", " 5", "+5", "1e1", "٣")]
        cases += [{"after": s} for s in ("", "o2", "O1", "o1 ")]
        cases += [{"limit": ["1", "2"]}, {"status": ["placed", "placed"]}, {"after": []}]
        for c in cases:
            self.assertEqual(raises(validate.orders_query, c, known), BAD, repr(c))

    def test_ledger(self):
        known = {"o1"}
        self.assertEqual(validate.ledger_query({}, known), {"limit": 50, "after": None})
        self.assertEqual(validate.ledger_query({"limit": "3", "after": "o1"}, known), {"limit": 3, "after": "o1"})
        for c in ({"limit": "0"}, {"limit": "201"}, {"after": "o9"}, {"limit": "x"}):
            self.assertEqual(raises(validate.ledger_query, c, known), BAD)


if __name__ == "__main__":
    unittest.main()
