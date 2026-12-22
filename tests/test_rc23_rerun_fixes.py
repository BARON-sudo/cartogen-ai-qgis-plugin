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
        res = self.phase({"success": True, "iso3": "YEM", "admin_level": "ADM1", "local_path": "C:/x/yem_admin1.geojson", "hdx_facts": facts, "file_name": "yem_admin1.geojson"})
        record = source_record.build("fetch_hdx_admin_boundaries", {"iso3": "YEM", "admin_level": "ADM1"}, res)
        self.assertEqual(record["licence"], facts["licence"])
        self.assertNotIn("differs per dataset", record["licence"])
        self.assertIn("OCHA Yemen", record["attribution"])
        self.assertIn("OCHA Yemen", record["name"])
        self.assertIn("2026-11-02", record["name"])
        self.assertEqual(record["url"], "https://data.humdata.org/dataset/cod-ab-yem")

    def test_without_the_dataset_facts_the_generic_record_stays(self):
        res = self.phase({"success": True, "iso3": "YEM", "admin_level": "ADM1", "local_path": "C:/x/y.geojson"})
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
