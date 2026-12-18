"""rc9 Windows run, row B1: execute_read_only_sql on project layers failed for EVERY query ('Failed to execute SQL query on virtual provider') because the virtual-layer URI was malformed.
Run on a real QGIS layer in the CI live job (and by hand in the 4.2.2 image on 2026-11-30, where the old code failed and this passes)."""
import unittest

try:
    from qgis.core import QgsFeature, QgsGeometry, QgsProject, QgsVectorLayer
    LIVE = True
except ImportError:
    LIVE = False


@unittest.skipUnless(LIVE, "requires real QGIS")
class TestReadOnlySqlOnProjectLayers(unittest.TestCase):
    def setUp(self):
        from tests.test_chat_widget_live import _boot_qgis
        _boot_qgis()
        QgsProject.instance().clear()
        self.addCleanup(QgsProject.instance().clear)
        layer = QgsVectorLayer("Polygon?crs=EPSG:4326&field=admin_name:string&field=population:integer", "smoke_admin", "memory")
        feats = []
        for i, (name, pop) in enumerate([("A", 1500), ("B", 2000), ("C", 1000)]):
            f = QgsFeature(layer.fields())
            f.setGeometry(QgsGeometry.fromWkt(f"POLYGON(({i} 0, {i + 0.9} 0, {i + 0.9} 1, {i} 1, {i} 0))"))
            f.setAttributes([name, pop])
            feats.append(f)
        layer.dataProvider().addFeatures(feats)
        QgsProject.instance().addMapLayer(layer)

    def test_an_order_by_query_on_a_project_layer_runs_and_is_sorted(self):
        from cartogen_ai.core.agent.tools.db_and_workflow_tools import execute_read_only_sql
        result = execute_read_only_sql("SELECT admin_name, population FROM smoke_admin ORDER BY population DESC")
        self.assertTrue(result.get("success"), result)
        self.assertEqual(result["provider"], "memory")           # always a snapshot (a live virtual layer crashed QGIS 4.4.0 against the canvas render)
        self.assertTrue(result["snapshot"])
        self.assertEqual(result["feature_count"], 3)
        rows = [f["admin_name"] for f in QgsProject.instance().mapLayersByName("sql_query_result")[0].getFeatures()]
        self.assertEqual(rows, ["B", "A", "C"])

    def test_a_write_is_still_refused(self):
        from cartogen_ai.core.agent.tools.db_and_workflow_tools import execute_read_only_sql
        self.assertIn("error", execute_read_only_sql("DELETE FROM smoke_admin"))


if __name__ == "__main__":
    unittest.main()
