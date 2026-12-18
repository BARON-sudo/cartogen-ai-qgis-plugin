"""Live check (real QGIS): virtual layers stacked on virtual layers do not freeze QGIS (2026-12-18 hang on the PC).

A Yemen report built Verified (virtual) -> Assessed (virtual) -> Sitrep_Map (virtual, joined to a boundary layer), then styled and labelled the
top one. The canvas drew it on a render thread while field_statistics read it on the GUI thread, and QGIS deadlocked for good: py-spy showed the
main thread waiting on a QSemaphore under four nested virtual-layer iterators, CPU flat, "Not Responding". The same chain, a background render
and a GUI-thread read hang a headless QGIS 4.2.3 too. create_virtual_layer now stores a query that reads another virtual layer as a snapshot.

The watchdog turns a regression into a failed run with every thread's stack instead of a CI job that never ends."""
import faulthandler
import sys
import time
import unittest

try:
    from qgis.core import (QgsFeature, QgsGeometry, QgsMapRendererParallelJob, QgsMapSettings, QgsPalLayerSettings, QgsProject,
                           QgsVectorLayer, QgsVectorLayerSimpleLabeling)
    from qgis.PyQt.QtCore import QSize
    from qgis.PyQt.QtGui import QColor
    QGIS_AVAILABLE = True
except ImportError:
    QGIS_AVAILABLE = False

WATCHDOG_SECONDS = 120
SLOW_SECONDS = 40      # fixed: about 5 s here; the stacked layers took 70 s or more on the same loop (and the PC's QGIS never came back)


@unittest.skipUnless(QGIS_AVAILABLE, "needs a real QGIS")
class TestStackedVirtualLayers(unittest.TestCase):
    def setUp(self):
        self.project = QgsProject.instance()
        self.project.removeAllMapLayers()

    def tearDown(self):
        faulthandler.cancel_dump_traceback_later()
        self.project.removeAllMapLayers()

    def _sources(self):
        boundary = QgsVectorLayer("Polygon?crs=EPSG:4326&field=adm1_pcode:string&field=adm1_name:string&field=hapi_code:string", "bnd", "memory")
        feats = []
        for i in range(22):
            f = QgsFeature(boundary.fields())
            f.setGeometry(QgsGeometry.fromWkt(f"POLYGON(({i} 0,{i + 1} 0,{i + 1} 1,{i} 1,{i} 0))"))
            f.setAttributes([f"YE{i:02d}", f"name{i}", f"c{i}"])
            feats.append(f)
        boundary.dataProvider().addFeatures(feats)
        hapi = QgsVectorLayer("None?field=code:string&field=share:double&field=period_end:string", "hapi", "memory")
        rows = []
        for i in range(22):
            f = QgsFeature(hapi.fields())
            f.setAttributes([f"C{i}", 35.0 + i, "2026-05-31"])
            rows.append(f)
        hapi.dataProvider().addFeatures(rows)
        for layer in (boundary, hapi):
            self.project.addMapLayer(layer)

    def _chain(self):
        from cartogen_ai.core.agent.tools.data_layer_tools import create_virtual_layer
        self._sources()
        verified = create_virtual_layer(
            "ver", 'SELECT b.geometry AS geometry, b.adm1_pcode, b.adm1_name, i.share AS pct FROM "bnd" b '
                   'LEFT JOIN "hapi" i ON upper(trim(b.hapi_code)) = upper(trim(i.code))', "geometry")
        assessed = create_virtual_layer(
            "ass", 'SELECT geometry, adm1_pcode, adm1_name, CAST(pct AS REAL) AS prevalence_pct FROM "ver" WHERE pct IS NOT NULL '
                   'ORDER BY CAST(pct AS REAL) DESC', "geometry")
        top = create_virtual_layer(
            "sm", 'SELECT b.geometry AS geometry, b.adm1_name, b.adm1_pcode, a.prevalence_pct FROM "bnd" b '
                  'LEFT JOIN "ass" a ON b.adm1_pcode = a.adm1_pcode', "geometry")
        return verified, assessed, top

    def test_a_query_on_a_virtual_layer_is_stored_as_a_snapshot(self):
        verified, assessed, top = self._chain()
        for result in (verified, assessed, top):
            self.assertTrue(result.get("success"), result)
        self.assertEqual(self.project.mapLayersByName("ver")[0].providerType(), "virtual")     # a query on plain layers stays live
        self.assertNotEqual(self.project.mapLayersByName("ass")[0].providerType(), "virtual")
        self.assertEqual(self.project.mapLayersByName("sm")[0].providerType(), "virtual")     # now only reads plain layers, so it stays live
        self.assertTrue(assessed.get("snapshot"))
        self.assertNotIn("snapshot", top)
        self.assertIn("snapshot", assessed["note"])
        self.assertNotIn("snapshot", verified)
        self.assertEqual((assessed["feature_count"], top["feature_count"]), (22, 22))

    def test_execute_read_only_sql_on_a_virtual_layer_is_stored_as_a_snapshot(self):
        from cartogen_ai.core.agent.tools.db_and_workflow_tools import execute_read_only_sql
        self._chain()
        self.project.removeMapLayer(self.project.mapLayersByName("sm")[0].id())
        out = execute_read_only_sql('SELECT adm1_name, pct FROM "ver"')
        self.assertTrue(out.get("success"), out)
        self.assertEqual(out["provider"], "memory")
        self.assertEqual(self.project.mapLayersByName("sql_query_result")[0].providerType(), "memory")
        self.project.removeMapLayer(self.project.mapLayersByName("sql_query_result")[0].id())
        plain = execute_read_only_sql('SELECT adm1_name FROM "bnd"')
        self.assertEqual(plain["provider"], "virtual")

    def test_the_chain_survives_a_background_render_while_the_gui_thread_reads_it(self):
        self._chain()
        layer = self.project.mapLayersByName("sm")[0]
        settings = QgsPalLayerSettings()
        settings.fieldName = "adm1_name"
        layer.setLabeling(QgsVectorLayerSimpleLabeling(settings))
        layer.setLabelsEnabled(True)
        ms = QgsMapSettings()
        ms.setLayers([layer])
        ms.setOutputSize(QSize(1200, 800))
        ms.setExtent(layer.extent())
        ms.setBackgroundColor(QColor("white"))
        faulthandler.dump_traceback_later(WATCHDOG_SECONDS, exit=True, file=sys.stderr)
        started = time.monotonic()
        reads = [self.project.mapLayersByName(n)[0] for n in ("ass", "sm")]
        for _round in range(40):
            jobs = [QgsMapRendererParallelJob(ms) for _ in range(4)]
            for job in jobs:
                job.start()
            for _read in range(15):
                for read in reads:
                    self.assertEqual(sum(1 for _f in read.getFeatures()), 22)
            for job in jobs:
                job.waitForFinished()
        faulthandler.cancel_dump_traceback_later()
        self.assertLess(time.monotonic() - started, SLOW_SECONDS, "the render and the reads blocked each other")


if __name__ == "__main__":
    unittest.main()
