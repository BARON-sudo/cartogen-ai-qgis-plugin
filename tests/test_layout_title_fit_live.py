"""Real QGIS (CI live job): a long title on a narrow page stays inside its bar. Before the fix a 40-character title on A3 portrait wrapped to
two 20 pt lines and the second line was cut by the 14 mm bar (found headless 2026-12-17)."""
import unittest

from tests.test_network_units_live import QGIS_LIVE_AVAILABLE, _boot

if QGIS_LIVE_AVAILABLE:
    from qgis.core import QgsFeature, QgsGeometry, QgsProject, QgsVectorLayer


@unittest.skipUnless(QGIS_LIVE_AVAILABLE, "needs real qgis.core bindings")
class TestTitleFits(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        why = _boot()
        if why:
            raise unittest.SkipTest(why)

    def setUp(self):
        QgsProject.instance().clear()
        self.addCleanup(QgsProject.instance().clear)
        layer = QgsVectorLayer("Polygon?crs=EPSG:4326&field=n:integer", "units", "memory")
        f = QgsFeature(layer.fields())
        f.setGeometry(QgsGeometry.fromWkt("POLYGON((44 15,44.5 15,44.5 15.5,44 15.5,44 15))"))
        f.setAttributes([1])
        layer.dataProvider().addFeatures([f])
        layer.updateExtents()
        QgsProject.instance().addMapLayer(layer)

    def _title_needed_mm(self, title, **kw):
        from cartogen_ai.core.agent.tools import layout_style as ls
        from cartogen_ai.core.agent.tools.layout_tools import create_print_layout
        result = create_print_layout(title, include_inset_map=False, **kw)
        self.assertTrue(result.get("success"), result)
        label = QgsProject.instance().layoutManager().layoutByName(result["layout_name"]).itemById("TITLE")
        needed = ls.measured_text_height_mm(label.text(), label.rect().width(), label.textFormat().font(), label.textFormat().size(), label.marginX(), 0.0)
        return needed, label

    def test_a_long_title_on_a3_portrait_fits_its_bar(self):
        needed, label = self._title_needed_mm("Yemen: mapped health facilities by governorate", page_orientation="portrait", page_size="A3")
        self.assertLessEqual(needed, label.rect().height() - 2 * label.marginY(), (needed, label.textFormat().size()))

    def test_a_short_title_keeps_the_full_size(self):
        from cartogen_ai.core.agent.tools import layout_style as ls
        _needed, label = self._title_needed_mm("Yemen health facilities")
        self.assertEqual(label.textFormat().size(), ls.TYPE_SCALE["title"])


if __name__ == "__main__":
    unittest.main()
