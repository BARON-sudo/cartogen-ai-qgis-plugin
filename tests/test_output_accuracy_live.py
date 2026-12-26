"""Phase 3 of the 1.20.0 task list (PLAN-119), real QGIS in the CI live job: counts, joins, buffers, filters, CRS and layer names (R11, R15, R14,
R12, R16, R10). Each test drives the real tool on small memory layers and checks the number the tool reports against what QGIS itself says.
The print-layout half is tests/test_print_accuracy_live.py; the offline half tests/test_phase3_output_accuracy.py."""
import os
import shutil
import tempfile
import unittest

from tests.test_network_units_live import QGIS_LIVE_AVAILABLE, _boot

if QGIS_LIVE_AVAILABLE:
    from qgis.core import QgsCoordinateReferenceSystem, QgsFeature, QgsGeometry, QgsProject, QgsVectorLayer


def _layer(uri, name, rows):
    """rows: [(wkt or None, [attributes])]"""
    layer = QgsVectorLayer(uri, name, "memory")
    feats = []
    for wkt, attrs in rows:
        f = QgsFeature(layer.fields())
        if wkt:
            f.setGeometry(QgsGeometry.fromWkt(wkt))
        f.setAttributes(attrs)
        feats.append(f)
    layer.dataProvider().addFeatures(feats)
    layer.updateExtents()
    QgsProject.instance().addMapLayer(layer)
    return layer


def _districts():
    return _layer("Polygon?crs=EPSG:4326&field=name:string", "districts", [
        ("POLYGON((35 31, 36 31, 36 32, 35 32, 35 31))", ["West"]),
        ("POLYGON((36 31, 37 31, 37 32, 36 32, 36 31))", ["East"]),
        ("POLYGON((37 31, 38 31, 38 32, 37 32, 37 31))", ["Empty"])])


def _clinics():
    return _layer("Point?crs=EPSG:4326&field=kind:string&field=beds:integer", "clinics", [
        ("POINT(35.2 31.5)", ["clinic", 5]), ("POINT(35.6 31.5)", ["clinic", 7]), ("POINT(35.8 31.2)", ["hospital", 40]),
        ("POINT(36.5 31.5)", ["clinic", 3])])


@unittest.skipUnless(QGIS_LIVE_AVAILABLE, "needs real qgis.core bindings")
class TestOutputAccuracy(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        why = _boot()
        if why:
            raise unittest.SkipTest(why)

    def setUp(self):
        QgsProject.instance().clear()
        self.addCleanup(QgsProject.instance().clear)
        self.tmp = tempfile.mkdtemp(prefix="cg_p3_")
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_r11_count_per_district_matches_count_points_in_polygon(self):
        import processing
        from cartogen_ai.core.agent.tools.vector_tools import spatial_join
        districts, clinics = _districts(), _clinics()
        res = spatial_join("districts", "clinics", mode="count")
        self.assertTrue(res.get("success"), res)
        out = QgsProject.instance().mapLayersByName(res["layer_name"])[0]
        got = {f["name"]: f[res["count_field"]] for f in out.getFeatures()}
        ref = processing.run("native:countpointsinpolygon", {"POLYGONS": districts, "POINTS": clinics, "FIELD": "n", "OUTPUT": "memory:"})["OUTPUT"]
        self.assertEqual(got, {f["name"]: f["n"] for f in ref.getFeatures()})
        self.assertEqual(got, {"West": 3, "East": 1, "Empty": 0})
        self.assertEqual((res["polygons"], res["total_counted"], res["polygons_with_none"]), (3, 4, 1))

    def test_r15_a_join_with_repeated_keys_says_what_it_did(self):
        from cartogen_ai.core.agent.tools.vector_tools import join_by_attribute
        _districts()
        _layer("None?field=name:string&field=need:integer", "needs", [(None, ["West", 10]), (None, ["West", 20]), (None, ["East", 5])])
        first = join_by_attribute("districts", "needs", "name", "name")
        self.assertTrue(first.get("success"), first)
        self.assertEqual(first["join_method"], "first")
        self.assertEqual(QgsProject.instance().mapLayersByName(first["layer_name"])[0].featureCount(), 3)
        self.assertIn("Only the FIRST matching row", first["cardinality_warning"])
        QgsProject.instance().removeMapLayers([lyr.id() for lyr in QgsProject.instance().mapLayersByName(first["layer_name"])])
        many = join_by_attribute("districts", "needs", "name", "name", method="one_to_many")
        self.assertTrue(many.get("success"), many)
        self.assertEqual(QgsProject.instance().mapLayersByName(many["layer_name"])[0].featureCount(), 4)   # West twice, East, Empty

    def test_r14_a_metre_distance_on_a_lat_lon_layer_is_refused(self):
        from cartogen_ai.core.agent.tools.vector_tools import buffer_analysis
        _clinics()
        before = len(QgsProject.instance().mapLayers())
        res = buffer_analysis("clinics", 5000)
        self.assertIn("error", res)
        self.assertIn("DEGREES", res["error"])
        self.assertEqual(len(QgsProject.instance().mapLayers()), before)

    def test_r12_statistics_and_counts_say_a_filter_is_on(self):
        from cartogen_ai.core.agent.tools.vector_tools import field_statistics, get_feature_count, run_query
        _clinics()
        q = run_query("clinics", "\"kind\" = 'clinic'")
        self.assertEqual((q["count"], q["unfiltered_total"]), (3, 4))
        stats = field_statistics("clinics", "beds")
        self.assertEqual(stats["unfiltered_total"], 4)
        self.assertIn("filter", stats["scope_note"])
        count = get_feature_count("clinics")
        self.assertEqual((count["feature_count"], count["unfiltered_total"]), (3, 4))

    def test_r12_an_export_with_no_instruction_writes_every_feature(self):
        from cartogen_ai.core.agent.tools.export_tools import _write_vector
        clinics = _clinics()
        clinics.selectByIds([next(clinics.getFeatures()).id()])
        out = os.path.join(self.tmp, "clinics.gpkg")
        res = _write_vector(clinics, out, "GPKG")
        self.assertTrue(res.get("success"), res)
        self.assertEqual(res["feature_count"], 4)
        self.assertFalse(res["only_selected_features"])
        self.assertIn("selected", res["scope_note"])
        self.assertEqual(QgsVectorLayer(out, "x", "ogr").featureCount(), 4)

    def test_r16_a_result_keeps_a_crs_that_has_no_epsg_code(self):
        from cartogen_ai.core.agent.tools.sampling_tools import design_sampling_frame
        custom = QgsCoordinateReferenceSystem.fromProj("+proj=tmerc +lat_0=0 +lon_0=36.3 +k=0.9996 +x_0=500000 +y_0=0 +ellps=WGS84 +units=m +no_defs")
        self.assertTrue(custom.isValid())
        self.assertEqual(custom.authid(), "")
        strata = QgsVectorLayer("Polygon?field=name:string&field=hh:integer", "strata", "memory")
        strata.setCrs(custom)
        f = QgsFeature(strata.fields())
        f.setGeometry(QgsGeometry.fromWkt("POLYGON((500000 3500000, 501000 3500000, 501000 3501000, 500000 3501000, 500000 3500000))"))
        f.setAttributes(["A", 100])
        strata.dataProvider().addFeatures([f])
        QgsProject.instance().addMapLayer(strata)
        res = design_sampling_frame("strata", stratum_field="name", population_attribute="hh", seed=1)
        self.assertTrue(res.get("success"), res)
        out = QgsProject.instance().mapLayersByName("survey_sample")[0]
        self.assertEqual(out.crs(), custom)
        self.assertTrue(all(500000 <= p.geometry().asPoint().x() <= 501000 for p in out.getFeatures()))

    def test_r10_a_name_two_layers_share_asks_which_and_an_id_works(self):
        from cartogen_ai.core.agent import agent_orchestrator as agent_mod
        _clinics()
        second = _clinics()
        agent = agent_mod.CartogenAi()
        agent._unconfirmed_untagged = lambda name, args: []  # PLAN-123: the untagged-layer question is not what this test checks
        asked = agent._real_execute_tool("get_feature_count", {"layer_name": "clinics"})
        self.assertTrue(asked.get("ambiguous_layer"), asked)
        self.assertIn(second.id(), asked["error"])
        by_id = agent._real_execute_tool("get_feature_count", {"layer_name": second.id()})
        self.assertEqual(by_id.get("feature_count"), 4, by_id)


if __name__ == "__main__":
    unittest.main()
