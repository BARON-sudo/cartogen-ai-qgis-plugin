"""Real QGIS (CI live job): a layout exported to PNG through the plugin's export step (layout_tools._export_layout) still succeeds, and the GDAL 'no update access'
error that QGIS's georeference step raises for every PNG reaches no handler outside the export (PLAN-106). Reproduced in the QGIS 4.2.2 image
on 2026-12-20; the rc22 Haiku run took the printed line for a failure."""
import os
import tempfile
import unittest

try:
    from qgis.core import QgsProject, QgsVectorLayer
    from osgeo import gdal
    LIVE = True
except ImportError:
    LIVE = False


@unittest.skipUnless(LIVE, "requires real QGIS")
class TestPngExportIsQuiet(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from tests.test_chat_widget_live import _boot_qgis
        _boot_qgis()

    def test_a_png_export_succeeds_and_no_gdal_error_escapes_it(self):
        from cartogen_ai.core.agent.tools import layout_tools
        from qgis.core import QgsCoordinateReferenceSystem, QgsLayoutItemMap, QgsPrintLayout, QgsRectangle
        from qgis.PyQt.QtCore import QRectF
        layer = QgsVectorLayer("Point?crs=EPSG:4326&field=n:integer", "pts", "memory")
        QgsProject.instance().addMapLayer(layer)
        self.addCleanup(QgsProject.instance().clear)
        layout = QgsPrintLayout(QgsProject.instance())
        layout.initializeDefaults()
        item = QgsLayoutItemMap(layout)
        item.attemptSetSceneRect(QRectF(10, 10, 200, 150))
        item.setCrs(QgsCoordinateReferenceSystem("EPSG:4326"))
        item.setExtent(QgsRectangle(0, 0, 10, 10))
        layout.addLayoutItem(item)
        seen = []
        gdal.PushErrorHandler(lambda cls, num, msg: seen.append(msg))
        self.addCleanup(gdal.PopErrorHandler)
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "quiet.png")
            result = layout_tools._export_layout(layout, out, 50)
            self.assertFalse(isinstance(result, dict) and "error" in result, result)
            self.assertTrue(os.path.getsize(out) > 0)
        self.assertEqual([m for m in seen if "update access" in m], [])


if __name__ == "__main__":
    unittest.main()
