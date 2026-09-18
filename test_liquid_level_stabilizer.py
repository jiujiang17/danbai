"""Tests for temporal validation of otherwise unchanged liquid-level detections."""

import unittest

from vision_functions import LiquidLevelStabilizer, liquid_level_is_safe


class LiquidLevelStabilizerTests(unittest.TestCase):
    def test_single_bad_frame_does_not_move_stable_level(self):
        stabilizer = LiquidLevelStabilizer()
        now = 0.0
        for value in (0.60, 0.61, 0.59, 0.62, 0.60, 0.61, 0.59):
            stable, _accepted, _reason = stabilizer.update(value, now)
            now += 0.03

        stable, accepted, reason = stabilizer.update(0.20, now)

        self.assertAlmostEqual(stable, 0.60, delta=0.02)
        self.assertFalse(accepted)
        self.assertEqual(reason, "median_rejected_outlier")

    def test_consistent_real_jump_is_accepted_after_confirmation(self):
        stabilizer = LiquidLevelStabilizer()
        now = 0.0
        for value in (0.60, 0.61, 0.59, 0.62, 0.60, 0.61, 0.59):
            stabilizer.update(value, now)
            now += 0.03

        decisions = []
        for value in (0.40, 0.41, 0.39, 0.40, 0.41, 0.40, 0.39):
            decisions.append(stabilizer.update(value, now))
            now += 0.03

        confirmed = [decision for decision in decisions if decision[2] == "confirmed_jump"]
        self.assertEqual(len(confirmed), 1)
        self.assertAlmostEqual(confirmed[0][0], 0.40, delta=0.02)
        self.assertTrue(confirmed[0][1])

    def test_short_missing_period_holds_then_expires(self):
        stabilizer = LiquidLevelStabilizer(missing_hold_seconds=0.5)
        stabilizer.update(0.60, 10.0)

        stable, accepted, reason = stabilizer.update(None, 10.4)
        self.assertEqual(stable, 0.60)
        self.assertFalse(accepted)
        self.assertEqual(reason, "holding_last_stable")

        stable, accepted, reason = stabilizer.update(None, 10.6)
        self.assertIsNone(stable)
        self.assertFalse(accepted)
        self.assertEqual(reason, "unreliable_timeout")

    def test_low_level_timer_uses_two_percent_recovery_hysteresis(self):
        self.assertFalse(liquid_level_is_safe(0.299, 0.30, False))
        self.assertTrue(liquid_level_is_safe(0.301, 0.30, False))
        self.assertFalse(liquid_level_is_safe(0.315, 0.30, True))
        self.assertTrue(liquid_level_is_safe(0.321, 0.30, True))


if __name__ == "__main__":
    unittest.main()
