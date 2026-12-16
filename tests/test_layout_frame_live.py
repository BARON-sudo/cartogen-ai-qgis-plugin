"""Smoke run 2026-12-15, row E3 step 2 (CI live job; written without a QGIS install, so CI's first run is its first execution): with only smoke_dem and smoke_points ticked
and the canvas at Zoom Full, the layout's main map frame must follow the points, not the whole DEM. The earlier unit tests pin the rule on plain numbers; this one runs the real
create_print_layout with a real QgsMapCanvas standing in for iface."""
import os
import unittest

from tests.test_network_units_live import QGIS_LIVE_AVAILABLE, _boot

if QGIS_LIVE_AVAILABLE:
    from qgis.core import QgsProject, QgsRasterLayer, QgsVectorLayer
    from qgis.gui import QgsMapCanvas

INPUTS = os.path.join(os.path.dirname(__file__), "..", "docs", "release_smoke_assets", "inputs")


class _FakeIface:
    def __init__(self, canvas):
        self._canvas = canvas

    def mapCanvas(self):
        return self._canvas


@unittest.skipUnless(QGIS_LIVE_AVAILABLE, "needs real qgis.core bindings")
class TestLayoutFrameFollowsVisibleVectors(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        why = _boot()
        if why:
            raise unittest.SkipTest(why)

    def setUp(self):
        QgsProject.instance().clear()
        self.addCleanup(QgsProject.instance().clear)

    def test_dem_and_points_ticked_after_zoom_full_frames_the_points(self):
        from cartogen_ai.core.agent.tools import layout_tools
        dem = QgsRasterLayer(os.path.join(INPUTS, "smoke_dem.tif"), "smoke_dem")
        points = QgsVectorLayer(os.path.join(INPUTS, "smoke_data.gpkg") + "|layername=smoke_points", "smoke_points", "ogr")
        admin = QgsVectorLayer(os.path.join(INPUTS, "smoke_data.gpkg") + "|layername=smoke_admin", "smoke_admin", "ogr")
        for layer in (dem, points, admin):
            self.assertTrue(layer.isValid(), layer.name())
            QgsProject.instance().addMapLayer(layer)
        root = QgsProject.instance().layerTreeRoot()
        root.findLayer(admin.id()).setItemVisibilityChecked(False)
        canvas = QgsMapCanvas()
        canvas.setDestinationCrs(dem.crs())
        canvas.setLayers([dem, points])
        canvas.zoomToFullExtent()
        original = layout_tools.iface
        layout_tools.iface = _FakeIface(canvas)
        self.addCleanup(setattr, layout_tools, "iface", original)
        res = layout_tools.create_print_layout("Frame test", confirmed=True, body_text="Finding")
        self.assertTrue(res.get("success"), res)
        layout = QgsProject.instance().layoutManager().layoutByName(res["layout_name"])
        main = layout.itemById("MAP_MAIN").extent()
        full = dem.extent()
        ratio = (main.width() * main.height()) / (full.width() * full.height())
        detail = f"main {main.toString(1)} vs dem {full.toString(1)}, area ratio {ratio:.2f}; canvas {canvas.extent().toString(1)}, canvas full {canvas.fullExtent().toString(1)}, visible {[lyr.name() for lyr in root.checkedLayers()]}"
        self.assertLess(ratio, 0.8, detail)

    def test_a_latlong_project_with_the_4326_points_and_unticked_duplicates_still_frames_the_points(self):
        """The run's project was built by repeated Add clicks (unticked duplicate layers stayed) and may have been in lat/long: same rule, other CRS."""
        from qgis.core import QgsCoordinateReferenceSystem
        from cartogen_ai.core.agent.tools import layout_tools
        dem = QgsRasterLayer(os.path.join(INPUTS, "smoke_dem.tif"), "smoke_dem")
        points = QgsVectorLayer(os.path.join(INPUTS, "smoke_network.gpkg") + "|layername=smoke_points_4326", "smoke_points", "ogr")
        admin = QgsVectorLayer(os.path.join(INPUTS, "smoke_data.gpkg") + "|layername=smoke_admin", "smoke_admin", "ogr")
        admin_again = QgsVectorLayer(os.path.join(INPUTS, "smoke_data.gpkg") + "|layername=smoke_admin", "smoke_admin", "ogr")
        for layer in (dem, points, admin, admin_again):
            self.assertTrue(layer.isValid(), layer.name())
            QgsProject.instance().addMapLayer(layer)
        root = QgsProject.instance().layerTreeRoot()
        for layer in (admin, admin_again):
            root.findLayer(layer.id()).setItemVisibilityChecked(False)
        canvas = QgsMapCanvas()
        canvas.setDestinationCrs(QgsCoordinateReferenceSystem("EPSG:4326"))
        canvas.setLayers([dem, points])
        canvas.zoomToFullExtent()
        original = layout_tools.iface
        layout_tools.iface = _FakeIface(canvas)
        self.addCleanup(setattr, layout_tools, "iface", original)
        res = layout_tools.create_print_layout("Frame test latlong", confirmed=True, body_text="Finding")
        self.assertTrue(res.get("success"), res)
        layout = QgsProject.instance().layoutManager().layoutByName(res["layout_name"])
        main = layout.itemById("MAP_MAIN").extent()
        full = canvas.fullExtent()
        ratio = (main.width() * main.height()) / (full.width() * full.height())
        detail = f"main {main.toString(4)} vs canvas full {full.toString(4)}, area ratio {ratio:.2f}"
        self.assertLess(ratio, 0.8, detail)


if __name__ == "__main__":
    unittest.main()
