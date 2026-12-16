import unittest

from cartogen_ai.core.agent.tools.layout_tools import scalebar_plan


class TestScalebarPlan(unittest.TestCase):
    """Smoke run 2026-12-15, row A1: scale-bar labels overlapped on four pages."""

    def test_a_city_scale_uses_metres_and_round_steps(self):
        unit, per, segments = scalebar_plan(25_000, 90)
        self.assertEqual(unit, "m")
        self.assertIn(per, (100, 200, 500))
        self.assertLessEqual(segments, 4)

    def test_the_labels_always_have_room(self):
        for scale in (1_000, 50_000, 1_000_000, 50_000_000):
            for width in (40, 90):
                unit, per, segments = scalebar_plan(scale, width)
                self.assertGreaterEqual(width / segments, 14.0)
                total_m = per * segments * (1000 if unit == "km" else 1)
                self.assertLessEqual(total_m, width / 1000.0 * scale * 1.0001)

    def test_a_huge_or_bad_scale_is_left_to_qgis(self):
        for bad in (0, -5, float("inf"), float("nan"), 5e10, None, "x"):
            self.assertIsNone(scalebar_plan(bad, 90))

    def test_the_segment_is_one_two_or_five_times_a_power_of_ten(self):
        _unit, per, _ = scalebar_plan(1_000_000, 90)
        mantissa = per / 10 ** __import__("math").floor(__import__("math").log10(per))
        self.assertIn(round(mantissa), (1, 2, 5))


if __name__ == "__main__":
    unittest.main()
