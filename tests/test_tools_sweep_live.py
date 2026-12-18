"""Live check (real QGIS): the everyday read, select, geoprocessing and SQL tools, run many times over a labelled, graduated layer, neither hang nor
corrupt memory.

2026-12-18: QGIS froze for good when field_statistics read a stack of virtual layers (PLAN-097). This sweep keeps that class of fault visible: a tool
that takes a lock it never frees shows up as a watchdog dump of every thread's stack instead of a CI job that never ends. It deliberately starts
no rendering: CI runs of the same sweep with hand-made QgsMapRendererParallelJobs, and with a QgsMapCanvas, crashed QGIS 4.2.2 and 4.4.0 inside
render worker threads (and once on the GUI thread) while tools added layers, while this render-free run passed 100 rounds on both. Whether a tool
that changes the project during a real canvas draw can crash QGIS is therefore OPEN, not settled; see docs/BUG_TRACKER.md."""
import faulthandler
import sys
import unittest

try:
    from qgis.core import (QgsFeature, QgsGeometry, QgsPalLayerSettings, QgsProject,
                           QgsVectorLayer, QgsVectorLayerSimpleLabeling)
    QGIS_AVAILABLE = True
except ImportError:
    QGIS_AVAILABLE = False

WATCHDOG_SECONDS = 1200      # a tool that blocks forever dumps every thread's stack here and ends the process
ROUNDS = 100


@unittest.skipUnless(QGIS_AVAILABLE, "needs a real QGIS")
class TestToolsSweep(unittest.TestCase):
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

    def test_everyday_tools_run_repeatedly_without_hanging_or_corrupting_memory(self):
        """A hundred rounds of the read, select, geoprocessing and SQL tools over one layer; tool outputs are removed after each round."""
        layer = self._build()
        faulthandler.dump_traceback_later(WATCHDOG_SECONDS, exit=True, file=sys.stderr)
        failures = []
        for _round in range(ROUNDS):
            for name, call, must_succeed in self._calls():
                result = call()
                self.assertIsInstance(result, (dict, list), name)
                if must_succeed and isinstance(result, dict) and result.get("error"):
                    failures.append((name, result["error"]))
            for out in [lyr for lyr in self.project.mapLayers().values() if lyr.name() not in ("bnd", "tbl", "joined")]:
                self.project.removeMapLayer(out.id())
        faulthandler.cancel_dump_traceback_later()
        self.assertEqual(failures, [])
        self.assertTrue(layer.isValid())


if __name__ == "__main__":
    unittest.main()
