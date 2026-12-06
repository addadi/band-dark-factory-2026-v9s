import unittest

from app import money

R = {"x": 10, "y": 12}


class Split(unittest.TestCase):
    def test_spec_example(self):
        self.assertEqual(money.split(8400, R, {"x": 30, "y": 18}), (5880, 860, 1660))

    def test_table(self):
        for price in (1000, 1001, 1003, 1999, 8400, 99999, 100000):
            for d in ({"x": 10, "y": 12}, {"x": 399, "y": 399}, {"x": 0, "y": 0}, {"x": 11, "y": 12}):
                r, c, p = money.split(price, R, d)
                self.assertEqual(r + c + p, price)
                self.assertEqual(r, price * 70 // 100)
                blocks = abs(10 - d["x"]) + abs(12 - d["y"])
                self.assertEqual(c, min(600 + 10 * blocks, price - r))
                self.assertGreaterEqual(p, 0)

    def test_courier_capped(self):
        self.assertEqual(money.split(1000, R, {"x": 399, "y": 399}), (700, 300, 0))
        self.assertEqual(money.split(1000, R, R), (700, 300, 0))


class Value(unittest.TestCase):
    def test_table(self):
        p = 8400
        self.assertEqual(money.order_value(p, -50), p)
        self.assertEqual(money.order_value(p, 0), p)
        self.assertEqual(money.order_value(p, 1), p * 1799 // 1800)
        self.assertEqual(money.order_value(p, 900), p // 2)
        self.assertEqual(money.order_value(p, 1800), 0)
        self.assertEqual(money.order_value(p, 1801), -(p // 2))
        self.assertEqual(money.order_value(1001, 1801), -500)
        self.assertEqual(money.undelivered_value(1001), -500)

    def test_travel(self):
        self.assertEqual(money.travel({"x": 0, "y": 0}, {"x": 3, "y": 4}), 140)
        self.assertEqual(money.travel({"x": 5, "y": 5}, {"x": 5, "y": 5}), 0)


if __name__ == "__main__":
    unittest.main()
