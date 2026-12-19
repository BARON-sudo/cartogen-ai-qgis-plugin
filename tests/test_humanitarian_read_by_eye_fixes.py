"""Regression tests for the defects found by reading humanitarian_tools.py line by line (2026-12-19 code audit).

Each test names the failure it pins. Everything is pure or mocked, so it runs without QGIS."""
import os
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from cartogen_ai.core.agent.tools import humanitarian_tools as ht


class TestOsmBoundingBox(unittest.TestCase):
    def test_a_string_in_the_bbox_is_refused_before_it_reaches_the_overpass_query(self):
        # The four values are interpolated into Overpass QL, so a string there was a query-injection route.
        with patch.object(ht, "_build_safe_opener") as opener:
            res = ht.fetch_osm_features("amenity", "hospital", ["1", "2", "3);out;(", "4"])
        self.assertIn("error", res)
        opener.assert_not_called()

    def test_nan_infinite_and_out_of_range_values_are_refused(self):
        for bad in ([float("nan"), 0, 1, 1], [0, 0, float("inf"), 1], [-95, 0, 1, 1], [0, 0, 1, 200], [5, 0, 1, 1], [0, 5, 1, 1]):
            box, err = ht._osm_bbox(bad, None, None, None)
            self.assertIsNone(box, bad)
            self.assertTrue(err, bad)

    def test_non_numbers_give_a_sentence_not_a_crash(self):
        box, err = ht._osm_bbox(None, "north", 1, None)
        self.assertIsNone(box)
        self.assertIn("numbers", err)

    def test_a_radius_box_near_the_pole_is_trimmed_to_the_globe(self):
        box, err = ht._osm_bbox(None, 89.99, 179.99, 50)
        self.assertIsNone(err)
        _s, _w, n, e = box
        self.assertLessEqual(n, 90.0)
        self.assertLessEqual(e, 180.0)

    def test_a_good_bbox_passes_unchanged(self):
        self.assertEqual(ht._osm_bbox([1, 2, 3, 4], None, None, None), ((1.0, 2.0, 3.0, 4.0), None))


class TestCountryCodeAndLevelValidation(unittest.TestCase):
    def test_geoboundaries_refuses_a_bad_iso3_and_a_bad_level(self):
        self.assertIn("iso3", ht.fetch_geoboundaries_network_phase("../x", "ADM1")["error"])
        self.assertIn("admin_level", ht.fetch_geoboundaries_network_phase("YEM", "ADM9")["error"])
        self.assertIn("admin_level", ht.fetch_geoboundaries_network_phase("YEM", "1/../2")["error"])

    def test_hdx_admin_boundaries_refuses_a_bad_iso3(self):
        self.assertIn("iso3", ht.fetch_hdx_admin_boundaries_network_phase("YE1", "ADM1")["error"])


class TestBuildingFootprintInputs(unittest.TestCase):
    def test_bbox_problem_names_wrong_types_and_shapes(self):
        self.assertTrue(ht._bbox_problem("abc"))
        self.assertTrue(ht._bbox_problem(["a", "b", "c", "d"]))
        self.assertTrue(ht._bbox_problem([0, 0, 1]))
        self.assertIsNone(ht._bbox_problem([1, 2, 3, 4]))

    def test_an_unreadable_footprint_file_is_an_error_not_a_success(self):
        bad_layer = MagicMock()
        bad_layer.isValid.return_value = False
        with patch.object(ht, "QGIS_AVAILABLE", True), \
             patch.object(ht, "QgsVectorLayer", return_value=bad_layer, create=True), \
             patch.object(ht, "QgsProject", create=True) as project:
            res = ht.add_building_footprints_layer_main_thread_phase(
                {"success": True, "location": "Yemen", "local_path": "/tmp/x.geojson"})
        self.assertIn("error", res)
        self.assertNotIn("success", res)
        project.instance.return_value.addMapLayer.assert_not_called()


class TestWorldPopLayer(unittest.TestCase):
    def test_an_unreadable_raster_is_an_error_not_a_success(self):
        bad = MagicMock()
        bad.isValid.return_value = False
        with patch.object(ht, "QGIS_AVAILABLE", True), \
             patch.object(ht, "QgsRasterLayer", return_value=bad, create=True), \
             patch.object(ht, "QgsProject", create=True) as project:
            res = ht.add_worldpop_population_layer_main_thread_phase({"iso3": "YEM", "year": 2020, "local_path": "/tmp/x.tif"})
        self.assertIn("error", res)
        self.assertNotEqual(res.get("success"), True)
        project.instance.return_value.addMapLayer.assert_not_called()

    def test_the_country_download_stops_at_the_size_cap(self):
        class _Resp:
            def read(self, n):
                return b"x" * n

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False
        opener = MagicMock()
        opener.open.return_value = _Resp()
        with tempfile.TemporaryDirectory() as tmp, \
             patch.object(ht, "_MAX_COUNTRY_FILE_BYTES", 3 * (1 << 20)), \
             patch.object(ht, "_is_safe_url", return_value=None), \
             patch.object(ht, "_build_safe_opener", return_value=opener):
            dest = os.path.join(tmp, "a.tif")
            with self.assertRaises(RuntimeError):
                ht._download_to_file("https://example.invalid/a.tif", dest)
            self.assertFalse(os.path.exists(dest))
            self.assertFalse(os.path.exists(dest + ".part"))


class TestIncidentLayerCrs(unittest.TestCase):
    @staticmethod
    def _layer(authid):
        layer = MagicMock()
        layer.crs.return_value.authid.return_value = authid
        return layer

    def test_a_layer_in_another_crs_is_refused(self):
        msg = ht._not_wgs84_layer_error(self._layer("EPSG:3857"), "Incidents")
        self.assertIn("EPSG:3857", msg)

    def test_a_wgs84_layer_and_an_unknown_crs_pass(self):
        self.assertIsNone(ht._not_wgs84_layer_error(self._layer("EPSG:4326"), "Incidents"))
        self.assertIsNone(ht._not_wgs84_layer_error(self._layer(""), "Incidents"))
        self.assertIsNone(ht._not_wgs84_layer_error(MagicMock(), "Incidents"))


if __name__ == "__main__":
    unittest.main()
