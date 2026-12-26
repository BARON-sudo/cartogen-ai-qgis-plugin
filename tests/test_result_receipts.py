"""Phase 7c (UI-13, UI-14): the receipt contract and what the result card says. Offline; the widgets are in tests/test_result_card_live.py.

Every card line comes from a receipt built from the tool's own result and checked against the project (a fake lookup here), never from the
reply text or from history."""
import os
import tempfile
import unittest

from cartogen_ai.core.agent import receipt as rc
from cartogen_ai.core.ui import result_model as rm

TOKENS = {"danger": "#B3261E", "warning_edge": "#B57422", "teal": "#087E83", "warning_text": "#9B5B16", "success": "#1E6C50",
          "ink": "#172B36", "line": "#D4DCE0"}


def facts(path, **kw):
    base = {"id": "lyr_1", "name": "Jordan ADM1", "valid": True, "feature_count": 12, "source_path": path, "provider": "ogr",
            "project_home": os.path.dirname(path), "profile_folder": "/profile/cartogen_ai", "project_saved": True, "is_vector": True}
    base.update(kw)
    return base


class TestBuildReceipt(unittest.TestCase):
    def test_a_read_only_call_has_no_receipt(self):
        self.assertIsNone(rc.build_receipt("get_layer_info", {}, {"success": True, "layer_name": "A", "feature_count": 3}))
        self.assertIsNone(rc.build_receipt("list_layers", {}, {"success": True}))

    def test_an_added_layer_and_an_export_and_an_edit(self):
        added = rc.build_receipt("buffer_layer", {}, {"success": True, "layer_name": "B", "feature_count": 4, "crs": "EPSG:4326"})
        self.assertEqual((added["action"], added["outcome"], added["feature_count"]), (rc.ADDED_LAYER, "succeeded", 4))
        exported = rc.build_receipt("export_layer", {}, {"success": True, "output_path": "/p/out.gpkg"})
        self.assertEqual(exported["action"], rc.EXPORTED_FILE)
        edited = rc.build_receipt("field_calculator", {"layer_name": "B"}, {"success": True, "layer_name": "B"})
        self.assertEqual(edited["action"], rc.EDITED_LAYER)
        printed = rc.build_receipt("export_map_layout", {}, {"success": True, "output_path": "/p/map.pdf"})
        self.assertEqual(printed["action"], rc.PRINTED_LAYOUT)

    def test_a_failed_load_still_gets_a_failure_receipt(self):
        r = rc.build_receipt("load_vector_layer", {"layer_name": "Roads"}, {"success": False, "error": "File not found"})
        self.assertEqual((r["action"], r["outcome"], r["layer_name"]), (rc.ADDED_LAYER, "failed", "Roads"))
        self.assertIn("File not found", r["error"])

    def test_a_local_path_is_never_the_source_line(self):
        r = rc.build_receipt("load_vector_layer", {}, {"success": True, "layer_name": "A", "feature_count": 1, "source": "/home/me/a.shp"})
        self.assertEqual(r["source"], "")
        r = rc.build_receipt("load_vector_layer", {}, {"success": True, "layer_name": "A", "feature_count": 1, "source": "geoBoundaries"})
        self.assertEqual(r["source"], "geoBoundaries")


class TestVerifyReceipt(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.path = os.path.join(self.dir, "data", "adm1.gpkg")
        os.makedirs(os.path.dirname(self.path))
        open(self.path, "w").close()
        self.receipt = rc.build_receipt("load_vector_layer", {}, {"success": True, "layer_name": "Jordan ADM1", "feature_count": 99})

    def test_the_count_is_read_from_the_layer_not_taken_from_the_tool(self):
        out = rc.verify_receipt(self.receipt, lambda i, n: facts(self.path, project_home=self.dir))
        self.assertEqual(out["feature_count"], 12)
        self.assertEqual(out["storage"], "project_folder")
        self.assertEqual(out["checks"], {"reopened_ok": True, "project_saved": True, "source_exists": True})

    def test_a_missing_source_file_turns_success_into_failure(self):
        os.remove(self.path)
        out = rc.verify_receipt(self.receipt, lambda i, n: facts(self.path))
        self.assertEqual((out["outcome"], out["error"]), ("failed", "Source file is missing."))

    def test_zero_features_is_a_failure_and_nothing_usable_was_added(self):
        out = rc.verify_receipt(self.receipt, lambda i, n: facts(self.path, feature_count=0))
        self.assertEqual(out["outcome"], "failed")
        self.assertIn("0 readable features", out["error"])

    def test_a_layer_gone_from_the_project_and_an_invalid_layer_fail(self):
        self.assertEqual(rc.verify_receipt(self.receipt, lambda i, n: None)["outcome"], "failed")
        self.assertEqual(rc.verify_receipt(self.receipt, lambda i, n: facts(self.path, valid=False))["outcome"], "failed")

    def test_storage_kinds(self):
        tmp = tempfile.gettempdir()
        self.assertEqual(rc.storage_kind(os.path.join(tmp, "x.gpkg"), "/proj", "/prof", temp_dir=tmp), "temp")
        self.assertEqual(rc.storage_kind("/prof/data/x.gpkg", "/proj", "/prof", temp_dir="/tmpx"), "profile_folder")
        self.assertEqual(rc.storage_kind("", provider="memory"), "memory")
        self.assertEqual(rc.storage_kind("/elsewhere/x.gpkg", "/proj", "/prof", temp_dir="/tmpx"), "external")

    def test_an_unsaved_project_is_never_verified_and_saved(self):
        out = rc.verify_receipt(self.receipt, lambda i, n: facts(self.path, project_home=self.dir, project_saved=False))
        self.assertNotIn(("verified", "Project source: verified & saved"), rm.lines(out))

    def test_a_layer_that_was_there_before_the_turn_gets_no_added_card(self):
        self.assertIsNone(rc.verify_receipt(self.receipt, lambda i, n: facts(self.path), existing_ids={"lyr_1"}))

    def test_an_export_is_checked_on_disk(self):
        r = rc.build_receipt("export_layer", {}, {"success": True, "output_path": self.path})
        self.assertEqual(rc.verify_receipt(r, lambda i, n: None)["outcome"], "succeeded")
        r = rc.build_receipt("export_layer", {}, {"success": True, "output_path": self.path + ".missing"})
        self.assertEqual(rc.verify_receipt(r, lambda i, n: None)["error"], "The output file is not on disk.")


class TestTurnReceipts(unittest.TestCase):
    def test_a_retried_load_shows_only_the_retry_and_pending_steps_get_none(self):
        path = tempfile.mkstemp(suffix=".gpkg")[1]
        calls = [("load_vector_layer", {"layer_name": "Roads"}, {"success": False, "error": "timeout"}),
                 ("load_vector_layer", {"layer_name": "Roads"}, {"success": True, "layer_name": "Roads", "feature_count": 5}),
                 ("field_calculator", {"layer_name": "Roads"}, {"status": "PREVIEW_REQUIRED", "requires_confirmation": True}),
                 ("get_layer_info", {}, {"success": True, "layer_name": "Roads", "feature_count": 5})]
        out = rc.turn_receipts(calls, lambda i, n: facts(path, name="Roads", project_home=os.path.dirname(path)))
        self.assertEqual([(r["layer_name"], r["outcome"]) for r in out], [("Roads", "succeeded")])

    def test_at_most_three_cards(self):
        calls = [("export_layer", {}, {"success": True, "output_path": f"/nowhere/{i}.csv"}) for i in range(5)]
        self.assertEqual(len(rc.turn_receipts(calls, lambda i, n: None)), 3)


class TestResultCardText(unittest.TestCase):
    def receipt(self, **kw):
        base = {"tool": "load_vector_layer", "outcome": "succeeded", "action": rc.ADDED_LAYER, "layer_id": "l1", "layer_name": "Jordan ADM1",
                "qualifier": "", "feature_count": 12, "count_unit": "governorates", "key_count": {"field": "adm1_pcode", "count": 12},
                "geometry": "Polygon", "crs": "EPSG:4326", "source": "geoBoundaries", "license": "CC BY 4.0", "output_path": "", "sha256": "",
                "size_bytes": None, "scope": {}, "warnings": [], "error": "", "done_so_far": [], "storage": "project_folder",
                "checks": {"source_exists": True, "reopened_ok": True, "project_saved": True}}
        base.update(kw)
        return base

    def test_success(self):
        r = self.receipt()
        self.assertEqual(rm.variant(r), "success")
        self.assertEqual(rm.title(r), "Jordan ADM1 · Added to map")
        self.assertEqual(rm.lines(r), [("metric", "12 governorates"), ("plain", "12 unique adm1_pcode"),
                                       ("plain", "Source: geoBoundaries · CC BY 4.0"), ("plain", "Geometry: polygon · EPSG:4326"),
                                       ("verified", "Project source: verified & saved")])
        self.assertEqual(rm.actions(r), ["Zoom to layer", "Details", "Print map"])
        self.assertEqual(rm.accessible_name(r), "Result: Jordan ADM1 added to map")

    def test_a_temporary_folder_is_a_warning_and_never_verified(self):
        r = self.receipt(storage="temp")
        self.assertEqual(rm.variant(r), "warning")
        self.assertIn(("warning", rm.TEMP_LINE), rm.lines(r))
        self.assertFalse(any(k == "verified" for k, _ in rm.lines(r)))

    def test_a_field_with_no_receipt_value_is_left_out(self):
        r = self.receipt(source="", license="", crs="", key_count=None, feature_count=None)
        self.assertEqual([k for k, _ in rm.lines(r)], ["verified"])

    def test_failure(self):
        r = self.receipt(outcome="failed", error="Source file is missing.", storage="")
        self.assertEqual(rm.title(r), "Couldn't add Jordan ADM1")
        self.assertEqual(rm.lines(r), [("danger", "Source file is missing."), ("plain", "Nothing was added to your project.")])
        self.assertEqual(rm.actions(r), ["Retry", "Details", "Copy error"])

    def test_partial_and_scope(self):
        self.assertEqual(rm.variant(self.receipt(outcome="partial")), "partial")
        r = self.receipt(scope={"filter_active": True, "unfiltered_total": 40})
        self.assertIn(("warning", "Counted 12 of 40 features: a filter is active."), rm.lines(r))

    def test_an_export_card(self):
        r = self.receipt(action=rc.EXPORTED_FILE, layer_name="", output_path="C:\\maps\\jordan.gpkg", feature_count=None, storage="",
                         checks={"output_exists": True})
        self.assertEqual(rm.title(r), "jordan.gpkg · Exported")
        self.assertIn(("plain", "File: jordan.gpkg"), rm.lines(r))
        self.assertEqual(rm.actions(r), ["Open file", "Show in folder", "Details"])

    def test_a_reply_that_states_another_count_is_flagged(self):
        r = self.receipt()
        self.assertTrue(rm.reply_contradicts("I added 13 governorates to the map.", r))
        self.assertFalse(rm.reply_contradicts("I added 12 governorates to the map.", r))
        self.assertFalse(rm.reply_contradicts("Done, the layer is on the map.", r))

    def test_the_frozen_block_has_no_buttons(self):
        html = rm.frozen_html(self.receipt(), TOKENS)
        self.assertIn("Jordan ADM1 · Added to map", html)
        self.assertNotIn("href", html)


if __name__ == "__main__":
    unittest.main()
