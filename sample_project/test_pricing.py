import unittest

from pricing import order_total


class OrderTotalTest(unittest.TestCase):
    def test_no_discount(self):
        self.assertEqual(order_total([20, 30]), 50)

    def test_ten_percent_off(self):
        self.assertEqual(order_total([100, 100], 10), 180)

    def test_discount_over_100_is_rejected(self):
        with self.assertRaises(ValueError):
            order_total([50], 120)


if __name__ == "__main__":
    unittest.main()
