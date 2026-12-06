import unittest

from app import money


class Split(unittest.TestCase):
    def test_spec_example_alone(self):
        # stage 1 example: blocks = 26 -> pay 260 when carried alone -> 600 + 260
        self.assertEqual(money.split(8400, 260), (5880, 860, 1660))

    def test_table(self):
        for price in (1000, 1001, 1003, 1999, 8400, 99999, 100000):
            for pay in (0, 1, 99, 260, 3000, 10 ** 6):
                r, c, p = money.split(price, pay)
                self.assertEqual(r + c + p, price)
                self.assertEqual(r, price * 70 // 100)
                self.assertEqual(c, min(600 + pay, price - r))
                self.assertGreaterEqual(p, 0)

    def test_courier_capped(self):
        self.assertEqual(money.split(1000, 4000), (700, 300, 0))
        self.assertEqual(money.split(1000, 0), (700, 300, 0))


class Share(unittest.TestCase):
    def test_leg_share_floor(self):
        self.assertEqual(money.leg_share(10, 1), 100)
        self.assertEqual(money.leg_share(10, 2), 50)
        self.assertEqual(money.leg_share(10, 3), 33)
        self.assertEqual(money.leg_share(7, 4), 17)
        self.assertEqual(money.leg_share(0, 3), 0)

    def test_blocks(self):
        self.assertEqual(money.blocks({"x": 0, "y": 0}, {"x": 3, "y": 4}), 7)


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
