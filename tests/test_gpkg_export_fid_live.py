"""A memory layer with its own `fid` attribute holding duplicate values (two merged HOT exports) must export to GeoPackage with every row kept.
Before the fix the driver took `fid` as the primary key and failed each duplicate with UNIQUE constraint (Yemen density run, 2026-12-18).
CI-only: written without a QGIS here."""
import os
import tempfile
import unittest

try:
    from qgis.core import QgsFeature, QgsGeometry, QgsPointXY, QgsVectorLayer
    QGIS_LIVE_AVAILABLE = True
except ImportError:
    QGIS_LIVE_AVAILABLE = False


@unittest.skipUnless(QGIS_LIVE_AVAILABLE, "requires real QGIS")
class TestExportDuplicateFid(unittest.TestCase):
    def test_duplicate_fid_attribute_keeps_all_rows(self):
        from tests.test_chat_widget_live import _boot_qgis
        _boot_qgis()
        from cartogen_ai.core.agent.services.script_isolation import _export_layer_to_gpkg
        layer = QgsVectorLayer("Point?crs=EPSG:4326&field=fid:integer&field=name:string", "t", "memory")
        feats = []
        for i in range(5):
            f = QgsFeature(layer.fields())
            f.setAttributes([1, f"n{i}"])
            f.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(i, i)))
            feats.append(f)
        layer.dataProvider().addFeatures(feats)
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "out.gpkg")
            _export_layer_to_gpkg(layer, path)
            back = QgsVectorLayer(path, "b", "ogr")
            self.assertTrue(back.isValid())
            self.assertEqual(back.featureCount(), 5)
            self.assertEqual({f["fid"] for f in back.getFeatures()}, {1})


if __name__ == "__main__":
    unittest.main()
