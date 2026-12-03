"""Synthetic boundary checks independent of archived market data."""
import math
import unittest

from replay import Bar, BID_MINUTE, CAP, FLOOR, TICK, floor_range, range_call


def bar(spot):
    return Bar(spot, spot, spot, spot)


class PathTests(unittest.TestCase):
    def setUp(self):
        self.bars = [bar(1.)] * 1440

    def test_last_valid_bid_tick(self):
        for price in (TICK**150, TICK**150.5, math.nextafter(TICK**151, 0)):
            with self.subTest(price=price):
                self.bars[BID_MINUTE] = bar(price)
                self.assertIsNotNone(range_call(self.bars))
        self.bars[BID_MINUTE] = bar(TICK**151)
        self.assertIsNone(range_call(self.bars))

    def test_last_minute_cap_still_pays_passive_holder(self):
        self.bars[-1] = Bar(1., CAP, 1., 1.)
        r = range_call(self.bars)
        self.assertGreater(r['passive'], 0)
        self.assertEqual(r['managed'], r['passive'])

    def test_ten_percent_below_floor_at_exit(self):
        self.bars[-3:] = [bar(FLOOR * .9)] * 3
        transfer, bound, escrow = floor_range(self.bars)
        self.assertAlmostEqual(transfer, escrow * .1)
        self.assertEqual(transfer, bound)


if __name__ == '__main__':
    unittest.main()
