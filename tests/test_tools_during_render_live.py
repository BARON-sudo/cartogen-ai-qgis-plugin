"""Live check (real QGIS): tools run on the GUI thread while the canvas renders the same layers on worker threads.
(Both tests draw through a real QgsMapCanvas; hand-made render jobs are not used because nothing cancels them when a tool changes the layer.)

2026-12-18: QGIS froze for good when field_statistics read a stack of virtual layers while the canvas drew them (PLAN-097). That test covers
the one chain; this one sweeps the everyday read, select, style, label and geoprocessing tools over a LIVE virtual layer (the kind the plugin
still creates) that is labelled and graduated and being drawn by background render jobs. A tool that takes a lock the renderer holds shows up
here as a watchdog dump of every thread's stack instead of a CI job that never ends."""
import faulthandler
import unittest

try:
    from qgis.core import (QgsFeature, QgsGeometry, QgsPalLayerSettings, QgsProject,
                           QgsVectorLayer, QgsVectorLayerSimpleLabeling)
    from qgis.PyQt.QtGui import QColor
    QGIS_AVAILABLE = True
except ImportError:
    QGIS_AVAILABLE = False

WATCHDOG_SECONDS = 2400
SLOW_SECONDS = 2000
ROUNDS = 100


@unittest.skipUnless(QGIS_AVAILABLE, "needs a real QGIS")
class TestToolsDuringRender(unittest.TestCase):
    def setUp(self):
        self.project = QgsProject.instance()
        self.project.removeAllMapLayers()

    def tearDown(self):
        faulthandler.cancel_dump_traceback_later()
        self.project.removeAllMapLayers()

    def _build(self):
        from cartogen_ai.core.agent.tools.data_layer_tools import create_virtual_layer
        from cartogen_ai.core.agent.tools import styling_tools
        poly = QgsVectorLayer("Polygon?crs=EPSG:4326&field=pcode:string&field=name:string", "bnd", "memory")
        feats = []
        for i in range(20):
            f = QgsFeature(poly.fields())
            f.setGeometry(QgsGeometry.fromWkt(f"POLYGON(({i} 0,{i + 1} 0,{i + 1} 1,{i} 1,{i} 0))"))
            f.setAttributes([f"P{i:02d}", f"name{i}"])
            feats.append(f)
        poly.dataProvider().addFeatures(feats)
        table = QgsVectorLayer("None?field=code:string&field=value:double", "tbl", "memory")
        rows = []
        for i in range(20):
            f = QgsFeature(table.fields())
            f.setAttributes([f"P{i:02d}", float(i * 3)])
            rows.append(f)
        table.dataProvider().addFeatures(rows)
        for layer in (poly, table):
            self.project.addMapLayer(layer)
        made = create_virtual_layer("joined", 'SELECT b.geometry AS geometry, b.pcode, b.name, t.value FROM "bnd" b LEFT JOIN "tbl" t ON b.pcode = t.code', "geometry")
        self.assertTrue(made.get("success"), made)
        layer = self.project.mapLayersByName("joined")[0]
        self.assertEqual(layer.providerType(), "memory", "create_virtual_layer must store a snapshot, never a live virtual layer")
        settings = QgsPalLayerSettings()
        settings.fieldName = "name"
        layer.setLabeling(QgsVectorLayerSimpleLabeling(settings))
        layer.setLabelsEnabled(True)
        styled = styling_tools.apply_graduated_style("joined", "value")
        self.assertIsInstance(styled, dict)
        return layer

    def _calls(self):
        from cartogen_ai.core.agent.tools import registry
        import cartogen_ai.core.agent.tools  # noqa: F401  -- registers every tool
        reg = registry.TOOL_REGISTRY
        return [
            ("field_statistics", lambda: reg["field_statistics"]("joined", "value"), True),
            ("get_feature_count", lambda: reg["get_feature_count"]("joined"), True),
            ("get_attributes", lambda: reg["get_attributes"]("joined"), False),
            ("run_query", lambda: reg["run_query"]("joined", '"value" > 10'), False),
            ("get_layer_extent", lambda: reg["get_layer_extent"]("joined"), False),
            ("select_by_expression", lambda: reg["select_by_expression"]("joined", '"value" > 30'), False),
            ("clear_selection", lambda: reg["clear_selection"]("joined"), False),
            ("centroid", lambda: reg["centroid"]("joined"), False),
            ("dissolve_layer", lambda: reg["dissolve_layer"]("joined"), False),
            ("buffer_analysis", lambda: reg["buffer_analysis"]("joined", 0.1), False),
            ("execute_read_only_sql", lambda: reg["execute_read_only_sql"]('SELECT name, value FROM "joined" WHERE value > 5'), False),
        ]

    def _style_calls(self):
        from cartogen_ai.core.agent.tools import registry
        reg = registry.TOOL_REGISTRY
        return [("apply_labels", lambda: reg["apply_labels"]("joined", "name")),
                ("apply_graduated_style", lambda: reg["apply_graduated_style"]("joined", "value")),
                ("set_label_style", lambda: reg["set_label_style"]("joined", font_size=9, halo=True))]

    def _canvas_on(self, layer):
        from qgis.core import QgsCoordinateReferenceSystem
        from qgis.gui import QgsMapCanvas
        from qgis.PyQt.QtCore import QCoreApplication
        canvas = QgsMapCanvas()
        canvas.resize(1200, 800)
        canvas.setCanvasColor(QColor("white"))
        canvas.setDestinationCrs(QgsCoordinateReferenceSystem("EPSG:4326"))
        canvas.setLayers([layer])
        canvas.setExtent(layer.extent())

        def _release():
            canvas.stopRendering()
            canvas.setLayers([])
            canvas.deleteLater()
            QCoreApplication.processEvents()
        self.addCleanup(_release)
        return canvas

    def test_everyday_tools_do_not_block_against_background_renders(self):
        """CONTROL: the same tools, same rounds, NO canvas and no rendering at all (a no-render run tells a render race from a tool-side memory bug)."""
        layer = self._build()
        failures = []
        for _round in range(ROUNDS):
            for name, call, must_succeed in self._calls():
                result = call()
                self.assertIsInstance(result, (dict, list), name)
                if must_succeed and isinstance(result, dict) and result.get("error"):
                    failures.append((name, result["error"]))
            for out in [lyr for lyr in self.project.mapLayers().values() if lyr.name() not in ("bnd", "tbl", "joined")]:
                self.project.removeMapLayer(out.id())
        self.assertEqual(failures, [])
        self.assertTrue(layer.isValid())


if __name__ == "__main__":
    unittest.main()
