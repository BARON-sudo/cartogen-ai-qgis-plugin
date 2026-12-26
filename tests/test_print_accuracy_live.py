"""Phase 3 of the 1.20.0 task list (PLAN-119), real QGIS in the CI live job: the printed scale on atlas pages (R09), the checks on the page as it
prints and the legend panel (R13), and every source credit in full (V8). Offline half: tests/test_phase3_output_accuracy.py."""
import os
import shutil
import tempfile
import unittest

from tests.test_network_units_live import QGIS_LIVE_AVAILABLE, _boot

if QGIS_LIVE_AVAILABLE:
    from qgis.core import QgsCoordinateReferenceSystem, QgsFeature, QgsGeometry, QgsProject, QgsVectorLayer


def _areas():
    layer = QgsVectorLayer("Polygon?crs=EPSG:4326&field=name:string", "areas", "memory")
    feats = []
    for name, wkt in (("small", "POLYGON((35 31, 35.1 31, 35.1 31.1, 35 31.1, 35 31))"),
                      ("large", "POLYGON((36 30, 39 30, 39 33, 36 33, 36 30))")):
        f = QgsFeature(layer.fields())
        f.setGeometry(QgsGeometry.fromWkt(wkt))
        f.setAttributes([name])
        feats.append(f)
    layer.dataProvider().addFeatures(feats)
    layer.updateExtents()
    QgsProject.instance().addMapLayer(layer)
    return layer


@unittest.skipUnless(QGIS_LIVE_AVAILABLE, "needs real qgis.core bindings")
class TestPrintAccuracy(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        why = _boot()
        if why:
            raise unittest.SkipTest(why)

    def setUp(self):
        QgsProject.instance().clear()
        self.addCleanup(QgsProject.instance().clear)
        QgsProject.instance().setCrs(QgsCoordinateReferenceSystem("EPSG:4326"))
        self.tmp = tempfile.mkdtemp(prefix="cg_p3print_")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.layer = _areas()

    def _make(self, **kw):
        from cartogen_ai.core.agent.tools.layout_tools import create_print_layout
        res = create_print_layout("Areas", zoom_to_layer="areas", confirmed=True, **kw)
        self.assertTrue(res.get("success"), res)
        return res, QgsProject.instance().layoutManager().layoutByName(res["layout_name"])

    def test_r09_each_atlas_page_prints_its_own_scale(self):
        from cartogen_ai.core.agent.tools.layout_tools import with_live_scale
        _res, layout = self._make(page_size="A4", page_orientation="Landscape")
        info, map_item = layout.itemById("MAP_INFO"), layout.itemById("MAP_MAIN")
        info.setText(with_live_scale(info.text()))
        atlas = layout.atlas()
        atlas.setCoverageLayer(self.layer)
        atlas.setEnabled(True)
        map_item.setAtlasDriven(True)
        atlas.beginRender()
        try:
            scales = []
            has = atlas.first()
            while has:
                text = info.currentText()
                self.assertIn(f"1:{round(map_item.scale()):,}", text)
                scales.append(round(map_item.scale()))
                has = atlas.next()
        finally:
            atlas.endRender()
        self.assertEqual(len(scales), 2)
        self.assertNotEqual(scales[0], scales[1])

    def test_r09_the_atlas_export_puts_the_plain_line_back(self):
        from cartogen_ai.core.agent.tools.layout_tools import export_layout_atlas
        res, layout = self._make(page_size="A4", page_orientation="Landscape")
        before = layout.itemById("MAP_INFO").text()
        out = export_layout_atlas(res["layout_name"], "areas", os.path.join(self.tmp, "atlas"), filename_field="name", output_format="png", dpi=40)
        self.assertTrue(out.get("success"), out)
        self.assertEqual(layout.itemById("MAP_INFO").text(), before)

    def test_r13_an_a3_layout_reports_checks_on_the_final_page(self):
        res, layout = self._make(page_size="A3", page_orientation="Landscape")
        checks = res.get("final_page_check")
        self.assertTrue(checks, res)
        footer = layout.itemById("FOOTER")
        self.assertAlmostEqual(checks["footer"]["box_mm"], footer.rect().height(), places=1)
        self.assertGreater(layout.pageCollection().page(0).pageSize().width(), 400)     # A3 landscape is 420 mm wide

    def test_r13_a_short_legend_gets_a_panel_its_own_height(self):
        from cartogen_ai.core.agent.tools.layout_style import LEGEND_PANEL_PAD_MM, measure_legend_size
        _res, layout = self._make(page_size="A4", page_orientation="Landscape")
        legend = layout.itemById("LEGEND")
        content = measure_legend_size(legend, layout)[1]
        self.assertLessEqual(legend.rect().height(), content + LEGEND_PANEL_PAD_MM + 1.0)

    def test_v8_every_source_is_named_in_full(self):
        sources = ["OpenStreetMap roads (OpenStreetMap contributors; 2026-12-20)", "Jordan ADM1 boundaries (OCHA via HDX; 2025-11-04)",
                   "WorldPop 2020 population (WorldPop, University of Southampton; 2020)", "Health facilities (Ministry of Health; 2026-06-01)"]
        _res, layout = self._make(page_size="A4", page_orientation="Landscape", sources=sources)
        footer = layout.itemById("FOOTER").text()
        body = layout.itemById("BODY_TEXT").text() if layout.itemById("BODY_TEXT") is not None else ""
        for entry in sources:
            name = entry.split(" (")[0]
            self.assertTrue(name in footer or name in body, f"{name} missing from the printed credits")
        self.assertNotIn(" more", footer.split("Sources:")[-1] if "Sources:" in footer else "")
        self.assertNotIn("~", footer)


if __name__ == "__main__":
    unittest.main()
