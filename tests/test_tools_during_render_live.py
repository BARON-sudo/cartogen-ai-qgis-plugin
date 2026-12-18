"""Live check (real QGIS): tools run on the GUI thread while the canvas renders the same layers on worker threads.
(Both tests draw through a real QgsMapCanvas; hand-made render jobs are not used because nothing cancels them when a tool changes the layer.)

2026-12-18: QGIS froze for good when field_statistics read a stack of virtual layers while the canvas drew them (PLAN-097). That test covers
the one chain; this one sweeps the everyday read, select, style, label and geoprocessing tools over a LIVE virtual layer (the kind the plugin
still creates) that is labelled and graduated and being drawn by background render jobs. A tool that takes a lock the renderer holds shows up
here as a watchdog dump of every thread's stack instead of a CI job that never ends."""
import faulthandler
import sys
import time
import unittest

try:
    from qgis.core import (QgsFeature, QgsGeometry, QgsPalLayerSettings, QgsProject,
                           QgsVectorLayer, QgsVectorLayerSimpleLabeling)
    from qgis.PyQt.QtGui import QColor
    from cartogen_ai.core.canvas_pause import renders_paused
    QGIS_AVAILABLE = True
except ImportError:
    QGIS_AVAILABLE = False

WATCHDOG_SECONDS = 420
SLOW_SECONDS = 300
ROUNDS = 25      # QGIS 4.4.0 crashed once in 4 CI runs with 6 rounds of a live virtual layer; many rounds make an intermittent crash likely to show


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

    def test_styling_tools_during_the_canvas_own_render_jobs(self):
        """Styling a layer while the canvas draws it, the way a chat turn does. The canvas (not hand-made render jobs) is what restarts a drawing
        when a layer's style changes, so this is the supported path; a hand-made QgsMapRendererParallelJob has nobody to cancel it, and changing the
        labelling under it corrupted the heap in CI (2026-12-18, 'malloc_consolidate(): unaligned fastbin chunk detected')."""
        from qgis.core import QgsCoordinateReferenceSystem
        from qgis.gui import QgsMapCanvas
        from qgis.PyQt.QtCore import QCoreApplication
        layer = self._build()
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
        faulthandler.dump_traceback_later(WATCHDOG_SECONDS, exit=True, file=sys.stderr)
        started = time.monotonic()
        for _round in range(ROUNDS):
            canvas.refresh()
            for name, call in self._style_calls():
                with renders_paused(canvas):
                    result = call()
                self.assertIsInstance(result, dict, name)
                QCoreApplication.processEvents()
            canvas.waitWhileRendering()
        faulthandler.cancel_dump_traceback_later()
        self.assertLess(time.monotonic() - started, SLOW_SECONDS, "the styling tools and the canvas blocked each other")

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
        """Hand-made QgsMapRendererParallelJobs were dropped here: with nobody to cancel them when a tool changed the layer under them they
        aborted the heap in CI ('malloc_consolidate(): unaligned fastbin chunk detected', 2026-12-18, 4.2.2, 100-round stress). A real canvas
        restarts its drawing on every layer change, which is what the plugin actually runs against."""
        from qgis.PyQt.QtCore import QCoreApplication
        layer = self._build()
        canvas = self._canvas_on(layer)
        faulthandler.dump_traceback_later(WATCHDOG_SECONDS, exit=True, file=sys.stderr)
        started = time.monotonic()
        failures = []
        for _round in range(ROUNDS):
            canvas.refresh()
            for name, call, must_succeed in self._calls():
                with renders_paused(canvas):      # what the dispatcher does around every tool call
                    result = call()
                self.assertIsInstance(result, (dict, list), name)      # get_attributes returns the field list itself
                if must_succeed and isinstance(result, dict) and result.get("error"):
                    failures.append((name, result["error"]))
                QCoreApplication.processEvents()
            canvas.waitWhileRendering()
            for out in [lyr for lyr in self.project.mapLayers().values() if lyr.name() not in ("bnd", "tbl", "joined")]:
                self.project.removeMapLayer(out.id())      # tool outputs from this round
        faulthandler.cancel_dump_traceback_later()
        self.assertEqual(failures, [])
        self.assertLess(time.monotonic() - started, SLOW_SECONDS, "tools and the renderer blocked each other")


if __name__ == "__main__":
    unittest.main()
