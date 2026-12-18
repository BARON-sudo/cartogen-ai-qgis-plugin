"""A zip that add_layer_from_path downloaded must still give its FEATURES after the temp zip is deleted (found 2026-12-18: HOT health-facility zip opened, counted 4,199 features, then
yielded none, so every per-governorate count was 0). Needs real qgis.core; skips itself without it. Written without a local QGIS: CI's first run is its first execution."""
import json
import os
import tempfile
import unittest
import zipfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from qgis.core import QgsProject
    LIVE = True
except ImportError:
    LIVE = False


@unittest.skipUnless(LIVE, "requires real QGIS")
class TestDownloadedZipKeepsItsFeatures(unittest.TestCase):
    def setUp(self):
        from tests.test_chat_widget_live import _boot_qgis
        _boot_qgis()
        QgsProject.instance().clear()
        self.addCleanup(QgsProject.instance().clear)

    def test_features_are_readable_after_the_downloaded_zip_is_removed(self):
        from cartogen_ai.core.agent.tools.vector_tools import add_layer_from_path
        obj = {"type": "FeatureCollection", "features": [{"type": "Feature", "properties": {"name": f"p{i}"}, "geometry": {"type": "Point", "coordinates": [44 + i * 0.1, 15]}} for i in range(5)]}
        folder = tempfile.mkdtemp(prefix="zip_dl_")
        path = os.path.join(folder, "download.zip")
        with zipfile.ZipFile(path, "w") as z:
            z.writestr("health_facilities.geojson", json.dumps(obj))
            z.writestr("README.txt", "x")
        res = add_layer_from_path(path, "pts", "https://example.invalid/pts_geojson.zip")
        self.assertTrue(res.get("success"), res)
        os.remove(path)                       # what the tool's own cleanup does right after loading
        layer = QgsProject.instance().mapLayersByName("pts")[0]
        self.assertEqual(len(list(layer.getFeatures())), 5)
