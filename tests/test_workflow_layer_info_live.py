"""BUG-2026-12-24-2 in real QGIS: workflow_file_tools.layer_info reads a loaded layer's geometry with the scoped Qgis.GeometryType
names. Point, line and polygon memory layers must come back as "point", "line" and "polygon", and a table without geometry as None,
exactly as the old QgsWkbTypes names gave. CI only (needs QGIS)."""
import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from qgis.core import QgsProject, QgsVectorLayer
    LIVE = True
except ImportError:
    LIVE = False


@unittest.skipUnless(LIVE, "requires real QGIS")
class TestWorkflowLayerInfoLive(unittest.TestCase):
    def setUp(self):
        from tests.test_network_units_live import _boot
        why = _boot()
        if why:
            self.skipTest(why)
        QgsProject.instance().clear()
        self.addCleanup(QgsProject.instance().clear)

    def test_geometry_of_each_layer_kind(self):
        from cartogen_ai.core.agent.tools import workflow_file_tools as wft
        cases = {"lip_point": ("Point?crs=EPSG:4326&field=name:string", "point"),
                 "lip_line": ("LineString?crs=EPSG:4326", "line"),
                 "lip_polygon": ("Polygon?crs=EPSG:4326", "polygon"),
                 "lip_table": ("None?field=id:integer", None)}
        for name, (uri, _) in cases.items():
            layer = QgsVectorLayer(uri, name, "memory")
            self.assertTrue(layer.isValid(), name)
            QgsProject.instance().addMapLayer(layer)
        for name, (_, expected) in cases.items():
            info = wft.layer_info(name)
            self.assertEqual(info["kind"], "vector", name)
            self.assertEqual(info["geometry"], expected, name)
        self.assertEqual(wft.layer_info("lip_point")["fields"], ["name"])


if __name__ == "__main__":
    unittest.main()
