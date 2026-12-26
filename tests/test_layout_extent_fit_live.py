"""R02 (1.20.0 findings register, Baron's audit A02 / code audit B1), real QGIS in the CI live job: the printed map shows ALL of the layer it was
zoomed to, on A4 and A3, portrait and landscape, and after its frame is resized. On 1.20.0 the Jordan ADM1 map printed latitudes 29.56-33.00
of the real 29.19-33.37 and reported success.

Written without a QGIS install here, so the CI live job (Linux, QGIS 4.2.2, no map canvas) is its first execution. The Windows check with the
map canvas open is Baron's hand test; a canvas changes where the target extent comes from, not the fit."""
import os
import shutil
import tempfile
import unittest

from tests.test_network_units_live import QGIS_LIVE_AVAILABLE, _boot

if QGIS_LIVE_AVAILABLE:
    from qgis.core import (QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsFeature, QgsGeometry, QgsProject, QgsRectangle,
                           QgsVectorLayer)

# A Jordan-sized polygon: the real ADM1 bounds from the audit (lon 34.95-39.30, lat 29.19-33.37), with a notch so it is not a plain box.
_JORDAN_WKT = "POLYGON((34.95 29.19, 39.30 29.19, 39.30 32.20, 38.80 33.37, 35.60 33.37, 34.95 31.50, 34.95 29.19))"


def _jordan():
    layer = QgsVectorLayer("Polygon?crs=EPSG:4326&field=name:string", "jordan_adm1", "memory")
    f = QgsFeature(layer.fields())
    f.setGeometry(QgsGeometry.fromWkt(_JORDAN_WKT))
    f.setAttributes(["Jordan"])
    layer.dataProvider().addFeatures([f])
    layer.updateExtents()
    return layer


@unittest.skipUnless(QGIS_LIVE_AVAILABLE, "needs real qgis.core bindings")
class TestPrintedMapShowsTheWholeLayer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        why = _boot()
        if why:
            raise unittest.SkipTest(why)

    def setUp(self):
        QgsProject.instance().clear()
        self.addCleanup(QgsProject.instance().clear)
        QgsProject.instance().setCrs(QgsCoordinateReferenceSystem("EPSG:4326"))
        self.layer = _jordan()
        QgsProject.instance().addMapLayer(self.layer)
        self.tmp = tempfile.mkdtemp(prefix="cg_r02_")
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def _layer_extent_in(self, map_item):
        extent = QgsRectangle(self.layer.extent())
        if map_item.crs().isValid() and map_item.crs() != self.layer.crs():
            extent = QgsCoordinateTransform(self.layer.crs(), map_item.crs(), QgsProject.instance()).transformBoundingBox(extent)
        return extent

    def _assert_shows_layer(self, map_item, label):
        # Checked here without the plugin's own helper, so the same test also runs (and fails) against 1.20.0.
        shown, data = map_item.extent(), self._layer_extent_in(map_item)
        slack = max(data.width(), data.height()) * 1e-4
        inside = (shown.xMinimum() <= data.xMinimum() + slack and shown.yMinimum() <= data.yMinimum() + slack
                  and shown.xMaximum() >= data.xMaximum() - slack and shown.yMaximum() >= data.yMaximum() - slack)
        self.assertTrue(inside, f"{label}: map shows {shown.toString(4)}, data runs {data.toString(4)}")

    def _make(self, **kw):
        from cartogen_ai.core.agent.tools.layout_tools import create_print_layout
        res = create_print_layout("Jordan governorates", zoom_to_layer="jordan_adm1", confirmed=True, body_text="Finding", **kw)
        self.assertTrue(res.get("success"), res)
        return res, QgsProject.instance().layoutManager().layoutByName(res["layout_name"])

    def test_a4_and_a3_in_both_orientations_show_the_whole_layer(self):
        for size in ("A4", "A3"):
            for orientation in ("Landscape", "Portrait"):
                with self.subTest(size=size, orientation=orientation):
                    out = os.path.join(self.tmp, f"jordan_{size}_{orientation}.pdf")
                    res, layout = self._make(page_size=size, page_orientation=orientation, output_path=out)
                    map_item = layout.itemById("MAP_MAIN")
                    self._assert_shows_layer(map_item, f"{size} {orientation}")
                    self.assertTrue(os.path.isfile(out) and os.path.getsize(out) > 0, res)
                    # the CRS/scale line states the scale the map prints at, after the final fit; on a lat/lon map that is the scale the
                    # scale bar draws (measured on the ellipsoid), not QGIS's map.scale() (1.20.1 test run, PLAN-129)
                    info = layout.itemById("MAP_INFO")
                    if info is not None:
                        from cartogen_ai.core.agent.tools.printed_scale import printed_scale
                        self.assertIn(f"1:{round(printed_scale(map_item)):,}", info.text())
                    QgsProject.instance().layoutManager().removeLayout(layout)

    def test_a_shorter_map_frame_still_shows_the_whole_layer(self):
        from cartogen_ai.core.agent.tools.layout_item_tools import edit_layout_item
        res, layout = self._make(page_size="A4", page_orientation="Landscape")
        map_item = layout.itemById("MAP_MAIN")
        height = map_item.sizeWithUnits().height()
        edited = edit_layout_item(res["layout_name"], "MAP_MAIN", height_mm=height * 0.6)
        self.assertTrue(edited.get("success"), edited)
        self._assert_shows_layer(layout.itemById("MAP_MAIN"), "after a 40% shorter frame")


if __name__ == "__main__":
    unittest.main()
