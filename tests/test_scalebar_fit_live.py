"""Smoke run 2026-12-15, row A1 (CI live job; written without a QGIS install, so CI's first run is its first execution): the layout's scale bar is sized from the map's real scale,
so its whole length is no longer than the ground its frame covers and every segment leaves room for its label."""
import unittest

from tests.test_network_units_live import QGIS_LIVE_AVAILABLE, _boot

if QGIS_LIVE_AVAILABLE:
    from qgis.core import QgsFeature, QgsGeometry, QgsProject, QgsVectorLayer
    from qgis.gui import QgsMapCanvas


class _FakeIface:
    def __init__(self, canvas):
        self._canvas = canvas

    def mapCanvas(self):
        return self._canvas


@unittest.skipUnless(QGIS_LIVE_AVAILABLE, "needs real qgis.core bindings")
class TestScalebarFitsItsFrame(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        why = _boot()
        if why:
            raise unittest.SkipTest(why)

    def setUp(self):
        QgsProject.instance().clear()
        self.addCleanup(QgsProject.instance().clear)

    def _layout_for(self, half_degrees):
        # One 'area' layer per sub-test: since R10 (PLAN-119) a name two layers share is asked about, not resolved to the first one.
        QgsProject.instance().removeMapLayers([lyr.id() for lyr in QgsProject.instance().mapLayersByName("area")])
        layer = QgsVectorLayer("Polygon?crs=EPSG:4326&field=n:string", "area", "memory")
        feature = QgsFeature(layer.fields())
        h = half_degrees
        feature.setGeometry(QgsGeometry.fromWkt(f"POLYGON((44 15,{44 + h} 15,{44 + h} {15 + h},44 {15 + h},44 15))"))
        layer.dataProvider().addFeatures([feature])
        layer.updateExtents()
        QgsProject.instance().addMapLayer(layer)
        # Without a canvas the layout's map keeps no extent and reports scale -inf (the first CI run of this test showed it), so a real QgsMapCanvas stands in for iface.
        from cartogen_ai.core.agent.tools import layout_tools
        canvas = QgsMapCanvas()
        canvas.setDestinationCrs(layer.crs())
        canvas.setLayers([layer])
        canvas.zoomToFullExtent()
        original = layout_tools.iface
        layout_tools.iface = _FakeIface(canvas)
        self.addCleanup(setattr, layout_tools, "iface", original)
        create_print_layout = layout_tools.create_print_layout
        res = create_print_layout("Scale bar test", confirmed=True, body_text="Finding", zoom_to_layer="area")
        self.assertTrue(res.get("success"), res)
        return QgsProject.instance().layoutManager().layoutByName(res["layout_name"])

    def test_the_bar_is_no_longer_than_its_map_and_each_segment_has_room_for_a_label(self):
        for half_degrees in (0.01, 0.5, 8.0):
            with self.subTest(half_degrees=half_degrees):
                layout = self._layout_for(half_degrees)
                bar = layout.itemById("SCALEBAR")
                map_item = layout.itemById("MAP_MAIN")
                from qgis.core import Qgis
                per_segment_m = bar.unitsPerSegment() * (1000.0 if bar.units() == Qgis.DistanceUnit.Kilometers else 1.0)
                bar_ground_m = per_segment_m * bar.numberOfSegments()
                frame_ground_m = map_item.rect().width() / 1000.0 * map_item.scale()
                detail = f"bar {bar_ground_m} m of frame {frame_ground_m} m, {bar.numberOfSegments()} segments, scale 1:{map_item.scale():.0f}, bar width {bar.rect().width()} mm"
                self.assertGreater(per_segment_m, 0, detail)
                self.assertLessEqual(bar_ground_m, frame_ground_m * 1.05, detail)
                self.assertGreaterEqual(bar.rect().width() / bar.numberOfSegments(), 12.0, detail)


if __name__ == "__main__":
    unittest.main()
