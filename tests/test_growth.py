"""Take-off detection rules. Run: python -m unittest discover tests"""
import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace as Snap

from app.growth import measure, pick_reference, take_off_reason

NOW = datetime(2026, 1, 10, 12)


def ago(hours):
    return NOW - timedelta(hours=hours)


def snap(hours, views):
    return Snap(at=ago(hours), reach=views, views=views)


def reason(snapshots, views, age_h, outlier=1.0, sensitivity="normal"):
    ref = pick_reference(snapshots, views, NOW)
    m = measure(views, ago(age_h), ref, NOW)
    return take_off_reason(m, views, ref.reach if ref else 0, ago(age_h), outlier, sensitivity, NOW)


class TakeOff(unittest.TestCase):
    def test_explosion_is_detected(self):
        self.assertEqual(reason([snap(24, 20_000)], 300_000, 48), "growth")

    def test_explosion_between_two_light_checks(self):
        self.assertEqual(reason([snap(3, 20_000)], 45_000, 72), "growth")

    def test_slowing_video_is_ignored(self):
        self.assertEqual(reason([snap(24, 1_000_000)], 1_100_000, 72), "")

    def test_steady_video_is_ignored(self):
        self.assertEqual(reason([snap(24, 100_000)], 133_000, 96), "")

    def test_small_numbers_are_ignored(self):
        self.assertEqual(reason([snap(24, 100)], 3_000, 72), "")

    def test_breakout_needs_no_history(self):
        self.assertEqual(reason([], 40_000, 12, outlier=8), "breakout")
        self.assertEqual(reason([], 40_000, 12, outlier=2), "")
        self.assertEqual(reason([], 40_000, 100, outlier=8), "")

    def test_sensitivity(self):
        self.assertEqual(reason([], 12_000, 12, outlier=4, sensitivity="high"), "breakout")
        self.assertEqual(reason([], 12_000, 12, outlier=4, sensitivity="low"), "")

    def test_views_can_go_down(self):
        self.assertEqual(measure(90, ago(48), snap(24, 100), NOW)["gain"], 0)

    def test_reference(self):
        snaps = [snap(100, 1), snap(30, 2), snap(20, 3), snap(0.2, 4)]
        self.assertEqual(pick_reference(snaps, 5, NOW).reach, 3)
        # Estimated and real views are never compared
        hidden = [Snap(at=ago(24), reach=2_000, views=0)]
        self.assertIsNone(pick_reference(hidden, 5, NOW))


if __name__ == "__main__":
    unittest.main()
