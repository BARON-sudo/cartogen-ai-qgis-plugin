"""A HOT OpenStreetMap export zip holds the data file next to a clipping boundary and a readme; the loader must open the data file by its inner name (Alaa's run, 2026-12-18).
Unit half runs without QGIS; the live half (real GDAL /vsizip/) runs in the qgis-live-tests CI job."""
import json
import os
import tempfile
import unittest
import zipfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from cartogen_ai.core.agent.tools import vector_tools as vt

try:
    from qgis.core import QgsProject, QgsVectorLayer
    QGIS_LIVE_AVAILABLE = True
except ImportError:
    QGIS_LIVE_AVAILABLE = False

POINTS = {"type": "FeatureCollection", "features": [{"type": "Feature", "properties": {"amenity": "hospital", "name": "A"}, "geometry": {"type": "Point", "coordinates": [44.0, 15.0]}},
                                                   {"type": "Feature", "properties": {"amenity": "clinic", "name": "B"}, "geometry": {"type": "Point", "coordinates": [44.2, 15.1]}}]}
BOUNDARY = {"type": "FeatureCollection", "features": [{"type": "Feature", "properties": {}, "geometry": {"type": "Polygon", "coordinates": [[[43, 14], [45, 14], [45, 16], [43, 14]]]}}]}


def hot_zip(members=None):
    path = os.path.join(tempfile.mkdtemp(prefix="cartogen_zip_"), "hotosm_yem_health_facilities_osm_geojson.zip")
    with zipfile.ZipFile(path, "w") as z:
        for name, text in (members or {"metadata.json": "{}", "README.txt": "ODbL", "config.yaml": "x", "clipping_boundary.geojson": json.dumps(BOUNDARY), "health_facilities.geojson": json.dumps(POINTS)}).items():
            z.writestr(name, text)
    return path


class TestZipMemberChoice(unittest.TestCase):
    def test_the_data_file_is_chosen_not_the_boundary_or_readme(self):
        self.assertEqual(vt.zip_geodata_members(hot_zip()), ["health_facilities.geojson"])

    def test_a_geopackage_beats_a_shapefile_beats_geojson_and_points_come_first(self):
        path = hot_zip({"a_polygons.geojson": "{}", "a_points.geojson": "{}", "a.shp": "x", "a.gpkg": "x", "LICENSE.txt": "x", "__MACOSX/a.gpkg": "x"})
        self.assertEqual(vt.zip_geodata_members(path), ["a.gpkg", "a.shp", "a_points.geojson", "a_polygons.geojson"])

    def test_archive_source_names_the_inner_file_and_falls_back_to_the_bare_archive(self):
        path = hot_zip()
        self.assertEqual(vt.archive_source(path, ".zip"), "/vsizip/" + path.replace("\\", "/") + "/health_facilities.geojson")
        empty = hot_zip({"Readme.txt": "x"})
        self.assertEqual(vt.archive_source(empty, ".zip"), "/vsizip/" + empty.replace("\\", "/"))
        self.assertEqual(vt.archive_source("/x/y.geojson", ".geojson"), "/x/y.geojson")
        self.assertEqual(vt.zip_geodata_members("/no/such.zip"), [])


@unittest.skipUnless(QGIS_LIVE_AVAILABLE, "requires real QGIS")
class TestZipLoadsLive(unittest.TestCase):
    def setUp(self):
        from tests.test_chat_widget_live import _boot_qgis
        _boot_qgis()
        QgsProject.instance().clear()
        self.addCleanup(QgsProject.instance().clear)

    def test_a_hot_style_zip_loads_as_a_two_point_layer(self):
        out = vt.add_layer_from_path(hot_zip(), "yem_facilities", "hdx://hotosm_yem_health_facilities/hotosm_yem_health_facilities_osm_geojson.zip", None)
        self.assertTrue(out.get("success"), out)
        layer = QgsProject.instance().mapLayersByName("yem_facilities")[0]
        self.assertIsInstance(layer, QgsVectorLayer)
        self.assertEqual(layer.featureCount(), 2)
