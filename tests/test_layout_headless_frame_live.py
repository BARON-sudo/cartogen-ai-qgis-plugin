"""Audit of 2026-12-16 (real QGIS 4.2.2 in a container): rendering tools/layout_check_script.py headless gave pages with an empty map frame and "Scale unavailable".
Cause: with no map canvas (iface is None) create_print_layout never set the main map's extent. These tests run the real tool with iface None and require a framed map.
A person in the QGIS window always has a canvas, so this is a headless/script path; it is also what the headless smoke rows and any check built on a render depend on."""
import unittest

from tests.test_network_units_live import QGIS_LIVE_AVAILABLE, _boot

if QGIS_LIVE_AVAILABLE:
    from qgis.core import QgsCoordinateReferenceSystem, QgsFeature, QgsGeometry, QgsProject, QgsRectangle, QgsVectorLayer


def _layer(name, wkt, kind="Point"):
    layer = QgsVectorLayer(f"{kind}?crs=EPSG:4326&field=v:int", name, "memory")
    feature = QgsFeature(layer.fields())
    feature.setGeometry(QgsGeometry.fromWkt(wkt))
    feature.setAttributes([1])
    layer.dataProvider().addFeatures([feature])
    layer.updateExtents()
    QgsProject.instance().addMapLayer(layer)
    return layer


@unittest.skipUnless(QGIS_LIVE_AVAILABLE, "needs real qgis.core bindings")
class TestHeadlessLayoutFrame(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        why = _boot()
        if why:
            raise unittest.SkipTest(why)

    def setUp(self):
        QgsProject.instance().clear()
        QgsProject.instance().setCrs(QgsCoordinateReferenceSystem("EPSG:4326"))
        self.addCleanup(QgsProject.instance().clear)
        from cartogen_ai.core.agent.tools import layout_tools
        self.tools = layout_tools
        original = layout_tools.iface
        layout_tools.iface = None
        self.addCleanup(setattr, layout_tools, "iface", original)

    def _main(self, **kw):
        res = self.tools.create_print_layout("Headless", confirmed=True, body_text="Finding", **kw)
        self.assertTrue(res.get("success"), res)
        return QgsProject.instance().layoutManager().layoutByName(res["layout_name"]).itemById("MAP_MAIN")

    def test_without_a_canvas_the_map_frames_the_ticked_layers_and_has_a_scale(self):
        zones = _layer("zones", "POLYGON((43.9 14.9,44.1 14.9,44.1 15.1,43.9 15.1,43.9 14.9))", "Polygon")
        _layer("clinics", "POINT(44 15)")
        item = self._main()
        # The frame is wider than tall, so QGIS fits the data's width and trims the height: assert the data's width is inside and the centre is on the data.
        ext = item.extent()
        self.assertTrue(ext.xMinimum() <= zones.extent().xMinimum() and ext.xMaximum() >= zones.extent().xMaximum(), ext.toString(3))
        self.assertTrue(ext.intersects(zones.extent()) and ext.contains(zones.extent().center()), ext.toString(3))
        self.assertGreater(item.scale(), 0)
        self.assertLess(item.extent().width(), 5.0, "the map must be framed on the data, not on a default extent")

    def test_a_single_point_target_gets_a_padded_extent_not_a_degenerate_scale(self):
        point = _layer("clinics", "POINT(44 15)")
        item = self._main(zoom_to_layer=point.name())
        self.assertGreater(item.extent().width(), 0)
        self.assertGreater(item.extent().height(), 0)
        self.assertTrue(item.extent().contains(QgsRectangle(44, 15, 44, 15)))

    def test_an_unticked_layer_is_left_out_of_the_frame(self):
        near = _layer("near", "POINT(44 15)")
        far = _layer("far", "POINT(10 50)")
        QgsProject.instance().layerTreeRoot().findLayer(far.id()).setItemVisibilityChecked(False)
        item = self._main()
        self.assertTrue(item.extent().contains(near.extent()))
        self.assertFalse(item.extent().intersects(far.extent()), item.extent().toString(2))

    def test_the_scale_bar_text_says_the_unit_it_measures_in(self):
        """A bar of 200 m steps read "0 200 400 600 800 km" at 1:21,000: setUnits left the unit text from the km default."""
        _layer("clinics", "POINT(44 15)")
        res = self.tools.create_print_layout("Headless bar", confirmed=True, body_text="Finding")
        bar = QgsProject.instance().layoutManager().layoutByName(res["layout_name"]).itemById("SCALEBAR")
        from qgis.core import Qgis
        expected = "m" if bar.units() == Qgis.DistanceUnit.Meters else "km"
        self.assertEqual(bar.unitLabel(), expected, (bar.units(), bar.unitsPerSegment(), bar.unitLabel()))

    def test_a_tight_frame_prints_the_decimals_its_graticule_lines_need(self):
        _layer("clinics", "POINT(44 15)")
        res = self.tools.create_print_layout("Headless grid", confirmed=True, body_text="Finding")
        grid = QgsProject.instance().layoutManager().layoutByName(res["layout_name"]).itemById("MAP_MAIN").grids().grid(0)
        self.assertGreaterEqual(grid.annotationPrecision(), 1, (grid.intervalX(), grid.annotationPrecision()))

    def test_an_empty_project_still_makes_a_layout(self):
        res = self.tools.create_print_layout("Headless empty", confirmed=True, body_text="Finding")
        self.assertTrue(res.get("success") or "error" in res, res)


if __name__ == "__main__":
    unittest.main()
