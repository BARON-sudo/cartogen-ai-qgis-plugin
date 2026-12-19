"""Regression tests for the defects found by reading export_tools.py line by line (2026-12-19 code audit). Pure or mocked: no QGIS needed."""
import os
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from cartogen_ai.core.agent.tools import export_tools as et


class TestPlainNumber(unittest.TestCase):
    def test_bool_nan_and_infinity_are_not_numbers_for_a_colour_scale(self):
        for bad in (True, False, float("nan"), float("inf"), -float("inf"), "3", None):
            self.assertFalse(et._is_plain_number(bad), bad)
        for good in (0, -2, 3.5):
            self.assertTrue(et._is_plain_number(good), good)

    def test_the_choropleth_greys_out_a_nan_value_instead_of_colouring_it(self):
        style = et._choropleth_style(lambda v: "#123456", "score")
        self.assertEqual(style({"properties": {"score": float("nan")}})["fillColor"], "#999999")
        self.assertEqual(style({"properties": {"score": True}})["fillColor"], "#999999")
        self.assertEqual(style({"properties": {"score": 2}})["fillColor"], "#123456")


class TestGeoJsonCoordinates(unittest.TestCase):
    def test_a_position_with_one_number_is_skipped_not_an_index_error(self):
        self.assertEqual(list(et._iter_geojson_coords({"type": "Point", "coordinates": [5]})), [])
        self.assertEqual(list(et._iter_geojson_coords({"type": "Point", "coordinates": [5, 6]})), [(5, 6)])
        self.assertEqual(list(et._iter_geojson_coords({"type": "LineString", "coordinates": [[1, 2], [3], [4, 5]]})), [(1, 2), (4, 5)])


class TestInlineScriptJson(unittest.TestCase):
    def test_script_closers_and_comment_openers_are_escaped(self):
        out = et._json_for_inline_script({"a": "</script><!--<script>"})
        self.assertNotIn("</", out)
        self.assertNotIn("<!--", out)


class TestStepDays(unittest.TestCase):
    def test_only_a_finite_number_of_one_or_more_is_accepted(self):
        for bad in (None, "30", 0, 0.5, -3, float("nan"), float("inf"), True):
            self.assertTrue(et._step_days_problem(bad), bad)
        for good in (1, 30, 7.0):
            self.assertIsNone(et._step_days_problem(good), good)


class TestSpatialVectorProblem(unittest.TestCase):
    def test_a_raster_is_named_as_a_raster_not_a_missing_attribute(self):
        raster = MagicMock(spec=["name", "crs"])
        self.assertIn("not a vector layer", et._spatial_vector_problem(raster, "dem", "generate_html_dashboard"))

    def test_a_table_without_geometry_is_refused_and_a_spatial_layer_passes(self):
        table = MagicMock()
        table.isSpatial.return_value = False
        self.assertIn("no geometry", et._spatial_vector_problem(table, "t", "generate_html_dashboard"))
        table.isSpatial.return_value = True
        self.assertIsNone(et._spatial_vector_problem(table, "t", "generate_html_dashboard"))


class TestAnimationFrameLimit(unittest.TestCase):
    def test_a_step_that_would_render_thousands_of_frames_is_refused_before_any_rendering(self):
        layer = MagicMock()
        layer.fields.return_value = [MagicMock(**{"name.return_value": "d"})]
        feats = [{"d": "2000-01-01"}, {"d": "2026-01-01"}]
        with patch.object(et, "QGIS_AVAILABLE", True), patch.object(et, "iface", MagicMock()), \
             patch.object(et, "_find_layer_by_name", return_value=layer), \
             patch.object(et, "_ck") as ck:
            ck.features.return_value = feats
            res = et.export_temporal_animation_frames("L", start_field="d", step_days=1)
        self.assertIn("frames", res.get("error", ""))
        layer.setSubsetString.assert_not_called()

    def test_a_bad_step_is_an_error_not_a_crash(self):
        layer = MagicMock()
        layer.fields.return_value = [MagicMock(**{"name.return_value": "d"})]
        with patch.object(et, "QGIS_AVAILABLE", True), patch.object(et, "iface", MagicMock()), \
             patch.object(et, "_find_layer_by_name", return_value=layer), \
             patch.object(et, "_ck") as ck:
            ck.features.return_value = [{"d": "2020-01-01"}]
            res = et.export_temporal_animation_frames("L", start_field="d", step_days="often")
        self.assertIn("step_days", res.get("error", ""))


class TestPrintMapExtension(unittest.TestCase):
    def test_an_unsupported_extension_is_refused(self):
        with patch.object(et, "QGIS_AVAILABLE", True), patch.object(et, "iface", MagicMock()):
            res = et.print_map(os.path.join(tempfile.gettempdir(), "map.tiff"))
        self.assertIn(".pdf", res.get("error", ""))


class TestReportNeverOverwrites(unittest.TestCase):
    def test_a_second_report_with_the_same_title_gets_a_counter(self):
        try:
            import docx  # noqa: F401
        except ImportError:
            self.skipTest("python-docx not installed")
        with tempfile.TemporaryDirectory() as home, patch.object(os.path, "expanduser", return_value=home):
            os.makedirs(os.path.join(home, "Desktop"))
            first = et.generate_report("Situation", "body")
            second = et.generate_report("Situation", "body")
        self.assertTrue(first.get("success"), first)
        self.assertTrue(second.get("success"), second)
        self.assertNotEqual(first["path"], second["path"])


if __name__ == "__main__":
    unittest.main()
