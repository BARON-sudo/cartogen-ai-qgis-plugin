"""The layout title shrinks to fit its bar (found headless 2026-12-17: a long title wrapped to two 20 pt lines and the second was cut)."""
import unittest

from cartogen_ai.core.agent.tools import layout_style as ls


class TestTitlePointSize(unittest.TestCase):
    def test_a_title_that_fits_keeps_the_full_size(self):
        self.assertEqual(ls.title_point_size(lambda size: True), ls.TYPE_SCALE["title"])

    def test_it_takes_the_largest_size_that_fits(self):
        self.assertEqual(ls.title_point_size(lambda size: size <= 15.0), 15.0)

    def test_it_never_goes_below_the_minimum(self):
        self.assertEqual(ls.title_point_size(lambda size: False), ls.TITLE_MIN_PT)


if __name__ == "__main__":
    unittest.main()
