"""Phase 7d (UI-19): left-to-right runs inside right-to-left text. Offline; the right-to-left dock is in tests/test_dock_layout_a11y_rtl_live.py."""
import unittest

from cartogen_ai.core.ui import bidi


class TestIsolates(unittest.TestCase):
    def test_file_names_crs_codes_units_and_addresses_are_isolated(self):
        text = "حفظت الطبقة في Jordan_ADM1.gpkg بنظام EPSG:4326 ضمن 12.5 km من https://data.example.org/x"
        out = bidi.isolate_ltr(text)
        for run in ("Jordan_ADM1.gpkg", "EPSG:4326", "12.5 km", "https://data.example.org/x"):
            self.assertIn(bidi.LRI + run + bidi.PDI, out)

    def test_plain_words_and_layer_names_are_left_alone(self):
        self.assertEqual(bidi.isolate_ltr("طبقة المحافظات Roads"), "طبقة المحافظات Roads")

    def test_already_isolated_text_is_not_wrapped_twice_and_stripping_restores_it(self):
        once = bidi.isolate_ltr("ملف out.csv")
        self.assertEqual(bidi.isolate_ltr(once), once)
        self.assertEqual(bidi.strip_isolates(once), "ملف out.csv")

    def test_the_card_edge_sits_on_the_leading_side(self):
        self.assertEqual((bidi.leading_side(False), bidi.leading_side(True)), ("left", "right"))


if __name__ == "__main__":
    unittest.main()
