"""Live QGIS: styling tools on a layer with no geometry refuse instead of crashing QGIS.

Field report 2026-12-19 (QGIS 4.2.3): access violation in QgsSymbol::setColor from
QgsCategorizedSymbolRenderer::updateColorRamp. QgsSymbol.defaultSymbol() returns None for a table and the old code
handed that None to a native renderer. A native crash kills the test process, so this test failing means the whole live
job dies -- exactly what it must catch. Written without a local QGIS: CI's first run is its first execution."""
import unittest

try:
    from qgis.core import QgsProject, QgsVectorLayer, QgsFeature
    LIVE = True
except ImportError:
    LIVE = False


def sq(x):
    from qgis.core import QgsGeometry
    return QgsGeometry.fromWkt(f"POLYGON(({x} 0,{x + 1} 0,{x + 1} 1,{x} 1,{x} 0))")


@unittest.skipUnless(LIVE, "requires real QGIS")
class TestStylingNoGeometry(unittest.TestCase):
    def setUp(self):
        from tests.test_network_units_live import _boot
        why = _boot()
        if why:
            self.skipTest(why)
        QgsProject.instance().clear()
        self.addCleanup(QgsProject.instance().clear)

    def _layer(self, uri, name, rows):
        layer = QgsVectorLayer(uri + "&field=kind:string&field=n:integer", name, "memory")
        self.assertTrue(layer.isValid())
        provider = layer.dataProvider()
        feats = []
        for kind, n, geom in rows:
            f = QgsFeature(layer.fields())
            f.setAttributes([kind, n])
            if geom is not None:
                f.setGeometry(geom)
            feats.append(f)
        provider.addFeatures(feats)
        QgsProject.instance().addMapLayer(layer)
        return layer

    def test_a_table_is_refused_by_every_symbol_building_style_tool(self):
        from cartogen_ai.core.agent.tools import styling_tools as st
        self._layer("None?", "Plain table", [("a", 1, None), ("b", 2, None), ("c", 3, None)])
        results = [
            st.apply_categorized_style("Plain table", "kind"),
            st.apply_graduated_style("Plain table", "n"),
            st.apply_graduated_style("Plain table", "n", breaks=[2]),
            st.apply_graduated_symbol_style("Plain table", "n"),
            st.apply_rule_based_style("Plain table", "kind", [{"value": "a", "color_hex": "#ff0000"}]),
            st.change_layer_color("Plain table", "#ff0000"),
        ]
        for res in results:
            self.assertIn("error", res, res)
            self.assertIn("no drawable geometry", res["error"], res)

    def test_a_polygon_layer_still_gets_a_distinct_colour_per_category(self):
        from cartogen_ai.core.agent.tools import styling_tools as st
        layer = self._layer("Polygon?crs=EPSG:4326", "Zones", [("a", 1, sq(0)), ("b", 2, sq(2)), ("c", 3, sq(4))])
        res = st.apply_categorized_style("Zones", "kind")
        self.assertTrue(res.get("success"), res)
        colours = {c.symbol().color().name() for c in layer.renderer().categories()}
        self.assertEqual(len(colours), 3, colours)

    def test_graduated_breaks_on_polygons_colours_every_range(self):
        from cartogen_ai.core.agent.tools import styling_tools as st
        layer = self._layer("Polygon?crs=EPSG:4326", "Rates", [("a", 1, sq(0)), ("b", 5, sq(2)), ("c", 9, sq(4))])
        res = st.apply_graduated_style("Rates", "n", breaks=[3, 6])
        self.assertTrue(res.get("success"), res)
        colours = {r.symbol().color().name() for r in layer.renderer().ranges() if r.symbol() is not None}
        self.assertGreaterEqual(len(colours), 3, colours)


if __name__ == "__main__":
    unittest.main()
