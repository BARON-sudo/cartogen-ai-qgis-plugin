"""Defects found by reading vector_tools.py line by line on 2026-12-19 (audit round 3). Each test fails on the code before the fix."""
import os
import tempfile
import unittest
import zipfile
from unittest.mock import MagicMock, patch

from cartogen_ai.core.agent.tools import vector_tools as vt

_MOD = "cartogen_ai.core.agent.tools.vector_tools"


class TestNumberChecks(unittest.TestCase):
    @patch(f"{_MOD}.QGIS_AVAILABLE", True)
    @patch(f"{_MOD}._find_layer_by_name")
    def test_buffer_refuses_a_non_finite_distance(self, find):
        find.return_value = MagicMock()
        for bad in (float("nan"), float("inf"), "far", True):
            self.assertIn("finite", vt.buffer_analysis("roads", bad).get("error", ""), repr(bad))

    @patch(f"{_MOD}.QGIS_AVAILABLE", True)
    def test_simplify_refuses_a_nan_tolerance(self):
        self.assertIn("positive", vt.simplify_geometry("roads", float("nan")).get("error", ""))

    def test_obfuscation_refuses_a_nan_radius_or_cell_size(self):
        self.assertIn("radius", vt._obfuscation_inputs("jitter", float("nan"), None, None)[1])
        self.assertIn("cell_size", vt._obfuscation_inputs("grid_snap", None, float("inf"), None)[1])
        self.assertEqual(vt._obfuscation_inputs("jitter", 50, None, None), (None, None))

    @patch(f"{_MOD}.QGIS_AVAILABLE", True)
    @patch(f"{_MOD}._find_layer_by_name")
    def test_field_statistics_ignores_nan_infinite_and_boolean_values(self, find):
        layer = MagicMock()
        field = MagicMock()
        field.name.return_value = "pop"
        layer.fields.return_value = [field]
        rows = []
        for value in (10, 20, float("nan"), float("inf"), True, None, "n/a", 30.0):
            feat = MagicMock()
            feat.__getitem__.side_effect = lambda key, v=value: v
            rows.append(feat)
        layer.getFeatures.return_value = rows
        find.return_value = layer
        res = vt.field_statistics("districts", "pop")
        self.assertEqual((res["count"], res["sum"], res["mean"], res["median"], res["max"]), (3, 60.0, 20.0, 20.0, 30.0))

    @patch(f"{_MOD}.QGIS_AVAILABLE", True)
    @patch(f"{_MOD}._find_layer_by_name")
    def test_rename_refuses_a_blank_name_and_trims_the_rest(self, find):
        layer = MagicMock()
        find.return_value = layer
        for blank in ("", "   ", None):
            self.assertIn("empty", vt.rename_layer("a", blank).get("error", ""), repr(blank))
        layer.setName.assert_not_called()
        res = vt.rename_layer("a", "  roads_2  ")
        layer.setName.assert_called_once_with("roads_2")
        self.assertIn("'roads_2'", res["message"])


class TestDownloadedArchiveUnpacking(unittest.TestCase):
    def _zip(self, folder):
        path = os.path.join(folder, "data.zip")
        with zipfile.ZipFile(path, "w") as z:
            z.writestr("health.geojson", '{"type":"FeatureCollection","features":[]}')
        return path

    def test_a_normal_archive_is_unpacked(self):
        with tempfile.TemporaryDirectory() as folder:
            path = self._zip(folder)
            source = "/vsizip/" + path.replace("\\", "/") + "/health.geojson"
            unpacked, reason = vt._keep_downloaded_archive(path, source)
            self.assertIsNone(reason)
            self.assertNotEqual(unpacked, source)
            self.assertTrue(os.path.isfile(unpacked))

    def test_an_archive_that_would_unpack_past_the_cap_is_kept_as_a_zip_not_left_in_the_download(self):
        # R01/A04 (1.20.1): this used to return the /vsizip/ path of the download itself, which is deleted after the layer is added.
        with tempfile.TemporaryDirectory() as folder:
            path = self._zip(folder)
            source = "/vsizip/" + path.replace("\\", "/") + "/health.geojson"
            with patch.object(vt, "_MAX_UNPACKED_BYTES", 10):
                kept, reason = vt._keep_downloaded_archive(path, source)
            self.assertIsNone(reason)
            self.assertTrue(kept.startswith("/vsizip/") and kept.endswith("/health.geojson"), kept)
            self.assertNotIn(path.replace("\\", "/"), kept)


class TestObfuscationDoesNotPublishItsSeed(unittest.TestCase):
    @patch(f"{_MOD}.QGIS_AVAILABLE", True)
    def test_the_result_never_echoes_the_seed_but_says_one_was_used(self):
        # Mock-only run through the reply assembly: a layer with one point, jitter, seed 424242.
        layer = MagicMock()
        layer.fields.return_value = []
        geom = MagicMock()
        geom.isEmpty.return_value = False
        feat = MagicMock()
        feat.geometry.return_value = geom
        feat.attributes.return_value = []
        with patch(f"{_MOD}._find_layer_by_name", return_value=layer), \
                patch(f"{_MOD}.QgsWkbTypes", create=True) as wkb, \
                patch(f"{_MOD}._obfuscation_size_problem", return_value=None), \
                patch(f"{_MOD}._ck.features", return_value=[feat]), \
                patch(f"{_MOD}._geometry_points", return_value=[MagicMock()]), \
                patch(f"{_MOD}._obfuscated_point", return_value=MagicMock()), \
                patch(f"{_MOD}._admin_snap_setup", return_value=(None, None, None, None)), \
                patch(f"{_MOD}.QgsVectorLayer", create=True), patch(f"{_MOD}.QgsFeature", create=True), \
                patch(f"{_MOD}.QgsGeometry", create=True), patch(f"{_MOD}.QgsProject", create=True), \
                patch(f"{_MOD}.require_valid_layer"), \
                patch("cartogen_ai.core.agent.tools.humanitarian_style.style_obfuscated_points"):
            wkb.geometryType.return_value = wkb.GeometryType.PointGeometry
            res = vt.obfuscate_sensitive_points("sens", "jitter", radius=50, seed=424242)
        self.assertTrue(res.get("success"), res)
        self.assertNotIn("seed", res)
        self.assertNotIn("424242", str(res))
        self.assertIn("seed_note", res)
        self.assertEqual(res["radius"], 50)


if __name__ == "__main__":
    unittest.main()
