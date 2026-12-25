"""Findings of the rc23 four-row rerun (L1, L5, L6, C30; 2026-12-22) whose cause is in the code or the card (PLAN-112).

1. L1 and L5: an OCHA boundary layer from fetch_hdx_admin_boundaries kept the generic source record ("differs per dataset", no publisher) although
   PR 884 wrote the licence into the layer's QGIS metadata: only load_hdx_resource passed source_record_override.
2. L6: USGS gives no PAGER alert for most events and the tool passed an empty string on; the model filled it with an alert level of its own.
3. L1: the food-insecurity join on adm1_srcid is right (the new COD-AB files keep HAPI's code there); the card asked for the P-code field.

The QGIS classes are replaced by fakes, so this runs without QGIS."""
import json
import pathlib
import types
import unittest
from unittest.mock import patch

from cartogen_ai.core.agent import source_record
from cartogen_ai.core.agent.tools import event_data_tools as ev
from cartogen_ai.core.agent.tools import hdx_layer_record as rec
from cartogen_ai.core.agent.tools import humanitarian_tools as ht

PACKAGE = {"name": "cod-ab-yem", "title": "Yemen - Subnational Administrative Boundaries", "license_title": "Creative Commons Attribution for Intergovernmental Organisations",
           "license_id": "cc-by-igo", "organization": {"title": "OCHA Yemen"}, "last_modified": "2026-11-02T10:00:00"}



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

class _Project:
    def mapLayersByName(self, name):
        return []

    def removeMapLayer(self, layer_id):
        pass

    def addMapLayer(self, layer):
        pass


class TestBoundarySourceRecordCarriesTheDatasetLicence(unittest.TestCase):
    def phase(self, fetch):
        fake_layer = types.SimpleNamespace(isValid=lambda: True, id=lambda: "x")
        with patch.object(ht, "QGIS_AVAILABLE", True), patch.object(ht, "QgsVectorLayer", lambda *a, **k: fake_layer, create=True), \
                patch.object(ht, "QgsProject", types.SimpleNamespace(instance=_Project), create=True), patch.object(ht, "_auto_label_admin", lambda layer: None), \
                patch.object(rec, "write_layer_metadata", return_value=True):
            return ht.add_hdx_admin_boundaries_layer_main_thread_phase(fetch)

    def test_the_source_record_names_the_licence_publisher_and_date(self):
        facts = ht._hdx_dataset_facts(PACKAGE)
        res = self.phase({"success": True, "iso3": "YEM", "admin_level": "ADM1", "local_path": _downloaded(self, "yem_admin1.geojson"), "hdx_facts": facts, "file_name": "yem_admin1.geojson"})
        record = source_record.build("fetch_hdx_admin_boundaries", {"iso3": "YEM", "admin_level": "ADM1"}, res)
        self.assertEqual(record["licence"], facts["licence"])
        self.assertNotIn("differs per dataset", record["licence"])
        self.assertIn("OCHA Yemen", record["attribution"])
        self.assertIn("OCHA Yemen", record["name"])
        self.assertIn("2026-11-02", record["name"])
        self.assertEqual(record["url"], "https://data.humdata.org/dataset/cod-ab-yem")

    def test_without_the_dataset_facts_the_generic_record_stays(self):
        res = self.phase({"success": True, "iso3": "YEM", "admin_level": "ADM1", "local_path": _downloaded(self)})
        self.assertNotIn("source_record_override", res)
        record = source_record.build("fetch_hdx_admin_boundaries", {"iso3": "YEM"}, res)
        self.assertIn("differs per dataset", record["licence"])
        self.assertEqual(ht._hdx_source_record_override({}), {})


class TestEarthquakeAlertIsExplicit(unittest.TestCase):
    def feature(self, alert):
        return {"type": "FeatureCollection", "features": [{"id": "us1", "geometry": {"coordinates": [43.1, 39.2, 10.0]},
                                                           "properties": {"mag": 4.8, "time": 1766400000000, "place": "20 km N of Ercis, Turkey", "alert": alert}}]}

    def test_no_pager_alert_says_none_and_fits_the_layer_field(self):
        event = ev.parse_usgs_features(self.feature(None))[0]
        self.assertEqual(event["alert"], "none")
        self.assertLessEqual(len(ev.NO_PAGER_ALERT), 10)            # the layer field is alert:string(10)
        self.assertEqual(event["title"], "20 km N of Ercis, Turkey")   # the place stays USGS's own words

    def test_a_real_alert_is_kept(self):
        self.assertEqual(ev.parse_usgs_features(self.feature("orange"))[0]["alert"], "orange")


class TestL1CardAcceptsTheAreaCodeJoin(unittest.TestCase):
    def test_the_card_explains_adm1_srcid(self):
        data = json.loads((pathlib.Path(__file__).resolve().parents[1] / "docs" / "CRISIS_SCENARIOS.json").read_text(encoding="utf-8"))
        l1 = next(s for s in data["scenarios"] if str(s.get("id", "")).startswith("CS1"))
        text = json.dumps(l1, ensure_ascii=False)
        self.assertIn("adm1_srcid", text)
        self.assertNotIn("joined by P-code, with the IPC source", text)


if __name__ == "__main__":
    unittest.main()


# ---- from the run's own evidence (four_requests_evidence.md, read on the owner's PC) ----------------------------------------------------------------

from cartogen_ai.core.agent.tools import hdx_resource_tool as hr  # noqa: E402
from cartogen_ai.core.agent.tools import layout_tools as lt  # noqa: E402
from cartogen_ai.core.services import response_guard as rg  # noqa: E402

L6_REPLY = ("The largest was **M5.8 on 19 December**, near Erciş, with a **yellow USGS alert**.\n\n"
            "[🔍 Zoom to earthquakes](cartogen://zoom/Middle%20East%20Earthquakes%20M4.5%2B%20%E2%80%94%20Last%2030%20Days)")
L5_REPLY = "Loaded **LBN_health_facilities_OSM_HOT**: **1,392 features**.\n\nSource: HOT/OpenStreetMap contributors via HDX, dated **2 December 2026**, licensed **ODbL 1.0**."
CREDIT = "Contains data from OpenStreetMap contributors, licensed under the Open Database License (ODbL) 1.0; exported by the Humanitarian OpenStreetMap Team (HOT)"


HDX_FILE = {"id": "a", "name": "yem_admin_boundaries.geojson.zip", "format": "GeoJSON", "url": "https://data.humdata.org/dataset/x/resource/a/download/y.zip"}
OTHER_FILE = {"id": "b", "name": "Portal page", "format": "Web", "url": "https://example.org/yemen"}
# The boundary layer name sits in its own line: next to "HAPI" (which contains "api") the secret scan read it as a key (main 11bfd7c, 2026-12-22).
BOUNDARY_LAYER = "YEM_ADM1_boundary_hdx"
SITREP_FIGURES = {"layer_name": "Yemen ADM1 Food Insecurity — HAPI", "label_field": "name", "value_field": "share_ipc3plus_pct", "top_n": 3}


class TestALinkIsNotAClaim(unittest.TestCase):
    """L6 (and L1, L3, L5 in the run before): the footnote "Not from a tool result: 2B" was the %2B of the reply's own zoom link."""

    def test_the_zoom_link_is_not_read_as_two_billion(self):
        self.assertEqual(rg.ungrounded_claims(L6_REPLY, "magnitude 5.8 34 km ESE of Erciş, Turkey alert yellow"), [])

    def test_a_real_unsupported_figure_is_still_flagged(self):
        self.assertEqual(rg.ungrounded_claims("About 2B people were affected.", "nothing"), ["2B"])
        self.assertEqual(rg.ungrounded_claims("See https://example.org/a%2Bb and 29.8M people.", "29,800,000"), [])


class TestTheOsmCreditIsNotFoldedIntoHot(unittest.TestCase):
    """L5 step 2: "HOT/OpenStreetMap contributors" passed the old check, so the credit was not appended."""

    def test_the_l5_reply_gets_the_credit(self):
        text = rg.apply_osm_credit_note(L5_REPLY, [CREDIT])
        self.assertTrue(text.startswith(L5_REPLY))
        self.assertIn(CREDIT, text)

    def test_a_proper_credit_is_left_alone(self):
        reply = "Data (c) OpenStreetMap contributors, ODbL 1.0, exported by HOT."
        self.assertEqual(rg.apply_osm_credit_note(reply, [CREDIT]), reply)
        self.assertNotEqual(rg.apply_osm_credit_note("OpenStreetMap contributors via HOT.", [CREDIT]), "OpenStreetMap contributors via HOT.")   # no licence named


class TestAskingForAFileHostedElsewhereLoadsNothing(unittest.TestCase):
    """C30 step 5: the model loaded the best HDX file to find out whether a non-HDX file exists."""

    def test_all_hosted_by_hdx_says_none_and_loads_nothing(self):
        out = hr.files_hosted_elsewhere({"name": "cod-ab-yem", "title": "Yemen", "resources": [HDX_FILE]})
        self.assertTrue(out["nothing_loaded"])
        self.assertEqual(out["hosted_elsewhere"], [])
        self.assertIn("none is hosted elsewhere", out["message"])
        self.assertIs(hr.add_hdx_resource_layer_main_thread_phase(out), out)          # no layer, no download

    def test_a_file_elsewhere_is_listed_as_a_link_and_not_downloaded(self):
        out = hr.files_hosted_elsewhere({"name": "x", "resources": [HDX_FILE, OTHER_FILE]})
        self.assertEqual([f["link"] for f in out["hosted_elsewhere"]], ["https://example.org/yemen"])
        self.assertIn("not downloaded", out["message"])

    def test_the_network_phase_does_not_download_when_asked_for_elsewhere(self):
        package = {"success": True, "result": {"name": "cod-ab-yem", "title": "Yemen", "resources": [HDX_FILE]}}
        with patch.object(ht, "_qgis_urlopen") as opener, patch.object(ht, "_read_capped", return_value=json.dumps(package).encode()), \
                patch.object(hr, "_prefetch_url_to_temp") as download:
            opener.return_value.__enter__.return_value = object()
            out = hr.load_hdx_resource_network_phase("cod-ab-yem", None, False, True)
        download.assert_not_called()
        self.assertTrue(out["nothing_loaded"])


class TestAReportMapDrawsItsOwnLayers(unittest.TestCase):
    """L1 request 6: a food-insecurity sitrep drew every ticked layer, so unrelated layers showed and a legend entry was dropped to fit."""

    def test_a_sitrep_with_key_figures_draws_that_layer_and_the_zoom_layer(self):
        names, _ = lt.map_layer_names(None, "sitrep", SITREP_FIGURES, BOUNDARY_LAYER)
        self.assertEqual(names, [SITREP_FIGURES["layer_name"], BOUNDARY_LAYER])

    def test_explicit_layers_win_and_a_standard_layout_keeps_every_ticked_layer(self):
        self.assertEqual(lt.map_layer_names(["a", "b", "a"], "sitrep", SITREP_FIGURES, "z")[0], ["a", "b"])
        self.assertEqual(lt.map_layer_names(None, "standard", None, "z")[0], [])
        self.assertEqual(lt.map_layer_names(None, "sitrep", None, "z")[0], [])

    def test_a_named_layer_that_is_missing_is_an_error_but_a_missing_default_is_not(self):
        with patch.object(lt, "_find_layer_by_name", return_value=None):
            layers, error = lt.choose_map_layers(["Nope"], "standard", None, "")
            self.assertEqual(layers, [])
            self.assertIn("Nope", error["error"])
            self.assertEqual(lt.choose_map_layers(None, "sitrep", SITREP_FIGURES, ""), ([], None))

    def test_the_schema_offers_layers(self):
        from cartogen_ai.core.agent.prompts import TOOLS_SCHEMA
        spec = next(t for t in TOOLS_SCHEMA if t["function"]["name"] == "create_print_layout")
        self.assertIn("layers", spec["function"]["parameters"]["properties"])
