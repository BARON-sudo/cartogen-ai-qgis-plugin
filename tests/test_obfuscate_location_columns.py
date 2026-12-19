"""obfuscate_sensitive_points copies every attribute, so a column that holds the original place defeats it. The tool now names such columns in its
reply (found by reading the tool, 2026-12-19 audit)."""
import unittest

from cartogen_ai.core.agent.tools.vector_tools import _location_like_fields


class TestLocationLikeFields(unittest.TestCase):
    def test_columns_that_hold_the_original_place_are_named(self):
        names = ["id", "Latitude", "LON", "x", "y", "street_address", "village", "x_coord", "gps", "lat_deg", "plus_code", "WKT", "geom"]
        self.assertEqual(_location_like_fields(names), [n for n in names if n != "id"])

    def test_ordinary_columns_are_left_alone(self):
        self.assertEqual(_location_like_fields(["id", "age", "sex", "pcode", "date", "category", "delta", "phone"]), [])

    def test_no_columns_is_fine(self):
        self.assertEqual(_location_like_fields([]), [])


if __name__ == "__main__":
    unittest.main()
