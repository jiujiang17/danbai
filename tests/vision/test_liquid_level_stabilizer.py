"""Tests for temporal validation of otherwise unchanged liquid-level detections."""

import unittest

from vision_functions import (
    LiquidLevelDisplayCalibration,
    LiquidLevelStabilizer,
    liquid_level_is_safe,
)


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


class LiquidLevelDisplayCalibrationTests(unittest.TestCase):
    def test_missing_post_fill_level_times_out_and_releases_layer_switch(self):
        now = [10.0]
        calibration = LiquidLevelDisplayCalibration(
            full_sample_count=5,
            full_capture_timeout_seconds=3.0,
            clock=lambda: now[0],
        )
        calibration.mark_trigger(0.30)
        calibration.mark_addition_complete()

        self.assertEqual(calibration.update(None, accepted=False), 0.0)
        now[0] = 12.99
        self.assertTrue(calibration.awaiting_full)

        now[0] = 13.0
        self.assertFalse(calibration.awaiting_full)
        self.assertEqual(calibration.update(None, accepted=False), 0.0)

    def test_trigger_is_zero_and_completed_refill_is_one_hundred_percent(self):
        calibration = LiquidLevelDisplayCalibration(full_sample_count=5)
        self.assertEqual(calibration.update(0.45, accepted=True), 0.45)

        calibration.mark_trigger(0.30)
        self.assertEqual(calibration.update(0.30, accepted=True), 0.0)

        calibration.mark_addition_complete()
        for value in (0.69, 0.71, 0.70, 0.72):
            self.assertEqual(calibration.update(value, accepted=True), 0.0)
        self.assertEqual(calibration.update(0.70, accepted=True), 1.0)
        self.assertAlmostEqual(calibration.full_ratio, 0.70)
        self.assertAlmostEqual(calibration.update(0.50, accepted=True), 0.50)

    def test_unaccepted_results_do_not_define_full_height(self):
        calibration = LiquidLevelDisplayCalibration(full_sample_count=2)
        calibration.mark_trigger(None)
        calibration.mark_addition_complete()

        self.assertEqual(calibration.update(0.80, accepted=False), 0.0)
        self.assertTrue(calibration.awaiting_full)
        self.assertEqual(calibration.update(0.79, accepted=True), 0.0)
        self.assertEqual(calibration.update(0.81, accepted=True), 1.0)
        self.assertAlmostEqual(calibration.full_ratio, 0.80)

    def test_new_refill_replaces_zero_and_full_points_only_after_completion(self):
        calibration = LiquidLevelDisplayCalibration(full_sample_count=1)
        calibration.mark_trigger(0.20)
        calibration.mark_addition_complete()
        self.assertEqual(calibration.update(0.80, accepted=True), 1.0)

        calibration.mark_trigger(0.25)
        self.assertEqual(calibration.update(0.25, accepted=True), 0.0)
        self.assertAlmostEqual(calibration.full_ratio, 0.80)
        calibration.mark_addition_complete()
        self.assertEqual(calibration.update(0.85, accepted=True), 1.0)
        self.assertAlmostEqual(calibration.full_ratio, 0.85)


if __name__ == "__main__":
    unittest.main()
