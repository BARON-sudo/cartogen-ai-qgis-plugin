"""The three plugin findings of the rc22 main rerun (Dec 21-22, 2026) that block 1.20.0 (PLAN-110).

1. L1 and L5 request 4: a food-insecurity request that names HAPI / IPC phases was matched to the WorldPop "estimate" task, and the model put
   population counts on a layer named "Food Insecurity". A request naming a published source keeps no directive from a task without that source's tool.
2. L6: the dashboard result told the model the page loads "OpenStreetMap basemap tiles" whatever basemap was used; the page had none.
3. C30 step 4: an OCHA COD-AB layer loaded by fetch_hdx_admin_boundaries had empty licence and source fields in Layer Properties.

The QGIS classes are replaced by fakes, so this runs without QGIS."""
import types
import unittest
from unittest.mock import patch

from cartogen_ai.core.agent import task_matcher as tm
from cartogen_ai.core.agent.tools import export_tools as et
from cartogen_ai.core.agent.tools import hdx_layer_record as hr
from cartogen_ai.core.agent.tools import humanitarian_tools as ht

L1_REQUEST_4 = "Show food insecurity (IPC phase 3 or worse) for Yemen by governorate from HAPI."
L5_REQUEST_4 = "Show food insecurity (IPC phase 3 or worse) for Lebanon by governorate from HAPI."



def _downloaded(test, name="y.geojson"):
    """A real file standing in for the temporary download: since R01 (1.20.1, PLAN-117) the add phase copies it before making the layer and fails
    when there is nothing to copy, so a made-up path such as C:/x/y.geojson no longer reaches the (mocked) layer."""
    import os
    import tempfile
    folder = tempfile.mkdtemp(prefix="cg_dl_test_")
    path = os.path.join(folder, name)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write('{"type":"FeatureCollection","features":[]}')
    import shutil
    test.addCleanup(shutil.rmtree, folder, True)
    return path

class TestANamedSourceIsNotSwappedForAnEstimate(unittest.TestCase):
    def test_the_rerun_requests_get_no_worldpop_directive(self):
        for query in (L1_REQUEST_4, L5_REQUEST_4, "map people in IPC phase 3+ in Sudan by state", "show displaced people in Syria from the humanitarian API"):
            verdict = tm.classify(query)
            self.assertEqual(verdict["reason"], "below confidence floor", query)

    def test_the_estimate_task_still_matches_when_no_source_is_named(self):
        verdict = tm.classify("Estimate populations facing food insecurity in Sudan")
        self.assertEqual(verdict["reason"], "confident")
        self.assertEqual(verdict["best"]["id"], "9.20")

    def test_a_task_that_carries_the_named_tool_keeps_its_directive(self):
        self.assertFalse(tm._names_a_source_the_task_lacks("food insecurity from hapi", {"tools": ["fetch_hapi_data", "apply_graduated_style"]}))
        self.assertTrue(tm._names_a_source_the_task_lacks("food insecurity from hapi", {"tools": ["fetch_worldpop_population"]}))
        self.assertFalse(tm._names_a_source_the_task_lacks("map the happiest districts", {"tools": ["fetch_worldpop_population"]}))


class TestTheDashboardNoteMatchesItsBasemap(unittest.TestCase):
    def test_no_basemap_claims_no_tiles(self):
        note = et.dashboard_connectivity_note("none")
        self.assertNotIn("OpenStreetMap", note)
        self.assertIn("no basemap tiles", note)
        self.assertIn("Do not say it loads map tiles", note)

    def test_each_basemap_names_its_own_tiles(self):
        self.assertIn("Esri World Imagery", et.dashboard_connectivity_note("satellite"))
        self.assertNotIn("OpenStreetMap", et.dashboard_connectivity_note("satellite"))
        self.assertIn("CARTO Positron", et.dashboard_connectivity_note("positron"))
        self.assertIn("Humanitarian OpenStreetMap", et.dashboard_connectivity_note("hot"))

    def test_default_and_unknown_fall_back_to_the_default_basemap(self):
        expected = et.dashboard_connectivity_note(et._DEFAULT_DASHBOARD_BASEMAP)
        self.assertEqual(et.dashboard_connectivity_note(None), expected)
        self.assertEqual(et.dashboard_connectivity_note("no-such-basemap"), expected)

    def test_both_dashboard_tools_use_it(self):
        import inspect
        source = inspect.getsource(et)
        self.assertEqual(source.count('"connectivity_note": dashboard_connectivity_note(basemap)'), 2)
        self.assertNotIn("libraries and OpenStreetMap basemap tiles from public CDNs", source)


class _Project:
    def __init__(self):
        self.added = []

    def mapLayersByName(self, name):
        return []

    def removeMapLayer(self, layer_id):
        pass

    def addMapLayer(self, layer):
        self.added.append(layer)


PACKAGE = {"name": "cod-ab-yem", "title": "Yemen - Subnational Administrative Boundaries", "license_title": "Creative Commons Attribution for Intergovernmental Organisations",
           "license_id": "cc-by-igo", "organization": {"title": "OCHA Yemen"}, "last_modified": "2026-11-02T10:00:00", "dataset_date": "[2023-01-01T00:00:00 TO *]"}


class TestTheBoundaryLayerKeepsItsLicence(unittest.TestCase):
    def test_the_dataset_facts_carry_the_licence_and_publisher(self):
        facts = ht._hdx_dataset_facts(PACKAGE)
        self.assertTrue(facts.get("licence"))
        self.assertEqual(facts.get("organization"), "OCHA Yemen")
        self.assertEqual(facts.get("page_url"), "https://data.humdata.org/dataset/cod-ab-yem")
        self.assertEqual(ht._hdx_dataset_facts(None).get("organization"), None)

    def test_the_main_thread_phase_writes_the_licence_into_the_layer(self):
        facts = ht._hdx_dataset_facts(PACKAGE)
        fake_layer = types.SimpleNamespace(isValid=lambda: True, id=lambda: "x")
        project = _Project()
        fetch = {"success": True, "iso3": "YEM", "admin_level": "ADM1", "local_path": _downloaded(self, "yem_admin1.geojson"), "dataset_title": PACKAGE["title"],
                 "source_url": "https://data.humdata.org/x.zip", "pcode_field": "adm1_pcode", "hdx_facts": facts, "file_name": "yem_admin1.geojson"}
        with patch.object(ht, "QGIS_AVAILABLE", True), patch.object(ht, "QgsVectorLayer", lambda *a, **k: fake_layer, create=True), \
                patch.object(ht, "QgsProject", types.SimpleNamespace(instance=lambda: project), create=True), patch.object(ht, "_auto_label_admin", lambda layer: None), \
                patch.object(hr, "write_layer_metadata", return_value=True) as write:
            res = ht.add_hdx_admin_boundaries_layer_main_thread_phase(fetch)
        self.assertTrue(res["success"])
        self.assertTrue(res["licence_recorded_on_layer"])
        self.assertEqual(res["licence"], facts["licence"])
        args = write.call_args[0]
        self.assertEqual(args[0], "YEM_ADM1_boundary_hdx")
        self.assertIs(args[1], facts)
        self.assertEqual(args[2]["name"], "yem_admin1.geojson")

    def test_no_facts_means_no_write_and_the_layer_is_still_added(self):
        fake_layer = types.SimpleNamespace(isValid=lambda: True, id=lambda: "x")
        project = _Project()
        with patch.object(ht, "QGIS_AVAILABLE", True), patch.object(ht, "QgsVectorLayer", lambda *a, **k: fake_layer, create=True), \
                patch.object(ht, "QgsProject", types.SimpleNamespace(instance=lambda: project), create=True), patch.object(ht, "_auto_label_admin", lambda layer: None), \
                patch.object(hr, "write_layer_metadata", return_value=True) as write:
            res = ht.add_hdx_admin_boundaries_layer_main_thread_phase({"success": True, "iso3": "YEM", "admin_level": "ADM1", "local_path": _downloaded(self)})
        self.assertTrue(res["success"])
        self.assertFalse(res["licence_recorded_on_layer"])
        self.assertEqual(res["licence"], "not stated on HDX")
        write.assert_not_called()
        self.assertEqual(len(project.added), 1)


if __name__ == "__main__":
    unittest.main()
