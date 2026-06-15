from __future__ import annotations

import unittest

from agentic_sdlc.budget import BudgetController, BudgetExceeded


class BudgetTests(unittest.TestCase):
    def test_warns_once_when_crossing_threshold(self) -> None:
        b = BudgetController(max_usd=10.0, warn_usd=5.0)
        b.add(4.0)
        self.assertFalse(b.should_warn())
        b.add(2.0)                 # now at 6.0, crosses 5.0
        self.assertTrue(b.should_warn())
        self.assertFalse(b.should_warn())  # only once

    def test_check_raises_when_exhausted(self) -> None:
        b = BudgetController(max_usd=1.0)
        b.add(0.99)
        b.check()                  # not yet exhausted
        b.add(0.02)                # now 1.01 >= 1.0
        self.assertTrue(b.is_exhausted())
        with self.assertRaises(BudgetExceeded):
            b.check()

    def test_remaining_tracks_spend(self) -> None:
        b = BudgetController(max_usd=5.0)
        b.add(1.5)
        self.assertAlmostEqual(b.remaining, 3.5)


if __name__ == "__main__":
    unittest.main()
