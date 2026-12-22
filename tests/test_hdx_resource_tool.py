"""load_hdx_resource: choosing the file, the HDX-host rule, the refusals, and the whole network phase over real HTTP against a local stand-in for HDX."""
import json
import threading
import unittest
from typing import ClassVar
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest.mock import patch

from cartogen_ai.core.agent import source_record
from cartogen_ai.core.agent.tools import hdx_resource_tool as hr

HOSTED = "https://data.humdata.org/dataset/x/resource/r1/download/a.geojson"


def res(rid, name, fmt, url=HOSTED, size=1000):
    return {"id": rid, "name": name, "format": fmt, "url": url, "size": size, "last_modified": "2026-01-01"}


class TestChoosing(unittest.TestCase):
    def test_the_best_openable_format_is_chosen_when_none_is_named(self):
        rows = [res("a", "table.csv", "CSV"), res("b", "layer.geojson", "GeoJSON"), res("c", "doc.pdf", "PDF"), res("d", "layer.gpkg", "Geopackage")]
        chosen, others, problem = hr.choose_resource(rows)
        self.assertIsNone(problem)
        self.assertEqual(chosen["id"], "b")
        self.assertEqual([o["id"] for o in others], ["d", "a"])          # the PDF is not offered at all

    def test_a_points_file_is_chosen_only_when_nothing_else_opens_or_it_is_named(self):
        # Haiku run 2026-12-20, C30: 'GeoJSON boundaries for Yemen' loaded yem_adminpoints.geojson (358 points) because HDX listed it first.
        pts = res("p", "yem_adminpoints.geojson", "GeoJSON", url="https://data.humdata.org/dataset/x/resource/p/download/yem_adminpoints.geojson")
        poly = res("q", "yem_admin_boundaries.geojson.zip", "ZIP", url="https://data.humdata.org/dataset/x/resource/q/download/yem_admin_boundaries.geojson.zip")
        chosen, others, _problem = hr.choose_resource([pts, poly])
        self.assertEqual(chosen["id"], "q")
        self.assertEqual([o["id"] for o in others], ["p"])                 # still offered
        self.assertEqual(hr.choose_resource([pts])[0]["id"], "p")
        self.assertEqual(hr.choose_resource([pts, poly], "adminpoints")[0]["id"], "p")

    def test_a_resource_is_found_by_id_or_by_part_of_its_name(self):
        rows = [res("a", "Admin 1 boundaries.geojson", "GeoJSON"), res("b", "Admin 2 boundaries.geojson", "GeoJSON")]
        self.assertEqual(hr.choose_resource(rows, "b")[0]["id"], "b")
        self.assertEqual(hr.choose_resource(rows, "admin 2")[0]["id"], "b")

    def test_an_ambiguous_or_unknown_name_is_refused_and_the_choices_are_listed(self):
        rows = [res("a", "Admin 1.geojson", "GeoJSON"), res("b", "Admin 2.geojson", "GeoJSON")]
        self.assertIn("matches 2 resources", hr.choose_resource(rows, "admin")[2])
        self.assertIn("Choose one of", hr.choose_resource(rows, "nothing")[2])

    def test_a_dataset_with_nothing_openable_says_what_it_does_have(self):
        chosen, _o, problem = hr.choose_resource([res("a", "report.pdf", "PDF"), res("b", "x.docx", "DOCX")])
        self.assertIsNone(chosen)
        self.assertIn("pdf", problem)

    def test_the_format_falls_back_to_the_file_extension(self):
        self.assertEqual(hr.resource_format({"format": "", "url": "https://data.humdata.org/a/b.GEOJSON"}), "geojson")

    def test_only_a_file_hosted_by_hdx_counts_as_hosted(self):
        self.assertTrue(hr.hdx_hosted({"url": HOSTED}))
        self.assertFalse(hr.hdx_hosted({"url": "https://example.org/data.geojson"}))
        self.assertFalse(hr.hdx_hosted({"url": "http://data.humdata.org/a.geojson"}))                 # not https
        self.assertFalse(hr.hdx_hosted({"url": "https://data.humdata.org.evil.example/a.geojson"}))   # a look-alike host
        self.assertFalse(hr.hdx_hosted({"url": "https://evil.example/https://data.humdata.org/a"}))

    def test_a_hot_export_on_hots_s3_host_is_hosted_but_look_alikes_are_not(self):
        hot = "https://production-raw-data-api.s3.amazonaws.com/ISO3/YEM/health_facilities/hotosm_yem_health_facilities_points_geojson.zip"
        self.assertTrue(hr.hdx_hosted({"url": hot}))
        self.assertTrue(hr.hot_export({"url": hot}))
        self.assertFalse(hr.hot_export({"url": HOSTED}))
        for bad in ("http://production-raw-data-api.s3.amazonaws.com/a.zip", "https://other-bucket.s3.amazonaws.com/a.zip", "https://s3.amazonaws.com/production-raw-data-api/a.zip",
                    "https://production-raw-data-api.s3.amazonaws.com.evil.example/a.zip", "https://user@production-raw-data-api.s3.amazonaws.com/a.zip",
                    "https://production-raw-data-api.s3.amazonaws.com:8443/a.zip"):
            self.assertFalse(hr.hdx_hosted({"url": bad}), bad)

    def test_the_search_tool_and_the_loader_agree_on_the_allowed_hosts(self):
        self.assertEqual(set(hr.ht._HDX_FETCH_HOSTS), {hr.HDX_FILE_HOST, hr.HOT_EXPORT_HOST})
        self.assertTrue(hr.ht._hosted_url("https://production-raw-data-api.s3.amazonaws.com/x.zip"))
        self.assertFalse(hr.ht._hosted_url("https://example.org/x.zip"))

    def test_the_reply_never_carries_a_file_url(self):
        self.assertNotIn("url", hr._public(hr.loadable_resources([res("a", "a.geojson", "GeoJSON")])[0]))

    def test_dataset_facts_carry_the_licence_reading_and_cap_the_caveats(self):
        facts = hr.dataset_facts({"title": "T", "name": "t", "license_title": "Creative Commons Attribution International", "caveats": "x" * 900, "archived": True,
                                  "organization": {"title": "OCHA"}})
        self.assertEqual(facts["organization"], "OCHA")
        self.assertTrue(facts["licence_reading"])
        self.assertLessEqual(len(facts["caveats"]), 604)
        self.assertTrue(facts["archived"])
        self.assertEqual(facts["page_url"], "https://data.humdata.org/dataset/t")


class _Hdx(BaseHTTPRequestHandler):
    package: ClassVar[dict] = {}

    def do_GET(self):
        body = json.dumps(self.package).encode()
        self.send_response(200 if self.package else 404)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


class TestNetworkPhase(unittest.TestCase):
    def _run(self, package, **kwargs):
        _Hdx.package = package
        server = HTTPServer(("127.0.0.1", 0), _Hdx)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        self.addCleanup(server.server_close)
        base = f"http://127.0.0.1:{server.server_port}/package_show?id="
        with patch.object(hr, "HDX_API", base):
            return hr.load_hdx_resource_network_phase("some-dataset", **kwargs)

    def _pkg(self, resources, **extra):
        return {"success": True, "result": {"name": "some-dataset", "title": "Some", "license_title": "Creative Commons Attribution International", "resources": resources, **extra}}

    def test_a_link_to_another_site_is_refused_and_not_fetched(self):
        out = self._run(self._pkg([res("a", "ext.geojson", "GeoJSON", url="https://example.org/ext.geojson")]))
        self.assertIn("link to another website", out["error"])
        self.assertEqual(out["dataset"]["title"], "Some")

    def test_a_hot_export_is_downloaded_flagged_as_osm_and_its_address_is_not_in_the_reply(self):
        hot = "https://production-raw-data-api.s3.amazonaws.com/ISO3/YEM/health_facilities/x.geojson"
        with patch.object(hr, "_prefetch_url_to_temp", return_value=("/tmp/x.geojson", True)) as dl, \
                patch.object(hr.ht, "check_download_size", return_value=None), patch.object(hr.ht, "_is_safe_url", return_value=None):
            out = self._run(self._pkg([res("a", "hotosm_yem_health_facilities.geojson", "GeoJSON", url=hot)], license_title="Open Database License (ODC-ODbL)"))
        self.assertTrue(out["success"], out)
        dl.assert_called_once_with(hot)
        self.assertTrue(out["resource"]["osm_export"])
        self.assertNotIn("url", out["resource"])
        self.assertNotIn("amazonaws", json.dumps({k: v for k, v in out.items() if k != "source_url"}))
        self.assertIn("ODbL", out["dataset"]["licence"])

    def test_a_dataset_available_only_on_request_is_refused(self):
        out = self._run(self._pkg([res("a", "a.geojson", "GeoJSON")], is_requestdata_type=True))
        self.assertIn("by request only", out["error"])

    def test_an_unknown_dataset_says_how_to_find_the_name(self):
        out = self._run({})
        self.assertIn("search_hdx_datasets", out["error"])

    def test_a_dataset_with_no_openable_file_returns_the_dataset_facts_and_an_error(self):
        out = self._run(self._pkg([res("a", "r.pdf", "PDF")]))
        self.assertIn("no file this tool can open", out["error"])

    def test_a_hosted_file_is_downloaded_and_the_reply_has_no_file_url(self):
        with patch.object(hr, "_prefetch_url_to_temp", return_value=("/tmp/x.geojson", True)) as dl, \
                patch.object(hr.ht, "check_download_size", return_value=None), patch.object(hr.ht, "_is_safe_url", return_value=None):
            out = self._run(self._pkg([res("a", "a.geojson", "GeoJSON"), res("b", "b.csv", "CSV")]))
        self.assertTrue(out["success"], out)
        dl.assert_called_once_with(HOSTED)
        self.assertEqual(out["resource"]["id"], "a")
        self.assertEqual([o["id"] for o in out["other_resources"]], ["b"])
        self.assertNotIn("url", out["resource"])

    def test_a_file_that_hdx_lists_as_large_returns_the_apply_card_without_a_head_request(self):
        with patch.object(hr, "_prefetch_url_to_temp") as dl, patch.object(hr.ht, "_ask_threshold_bytes", return_value=50_000_000), \
                patch.object(hr.ht, "check_download_size") as probe, patch.object(hr.ht, "_is_safe_url", return_value=None):
            out = self._run(self._pkg([res("a", "a.geojson", "GeoJSON", size=200_000_000)]))
        self.assertEqual(out["status"], "PREVIEW_REQUIRED")
        self.assertEqual(out["size_mb"], 200.0)
        dl.assert_not_called()
        probe.assert_not_called()                                   # HDX refuses HEAD; its own listed size is what decides

    def test_a_small_listed_size_downloads_and_an_unlisted_size_falls_back_to_the_probe(self):
        with patch.object(hr, "_prefetch_url_to_temp", return_value=("/tmp/x", True)), patch.object(hr.ht, "_ask_threshold_bytes", return_value=50_000_000), \
                patch.object(hr.ht, "_is_safe_url", return_value=None), patch.object(hr.ht, "check_download_size", return_value=None) as probe:
            small = self._run(self._pkg([res("a", "a.geojson", "GeoJSON", size=1000)]))
            unknown = self._run(self._pkg([res("a", "a.geojson", "GeoJSON", size=None)]))
        self.assertTrue(small["success"] and unknown["success"])
        probe.assert_called_once()                                  # only the unknown-size file used the Content-Length probe

    def test_a_bad_dataset_name_is_refused_before_any_request(self):
        for bad in ("", "Some Title With Spaces", "https://data.humdata.org/dataset/x", "../etc"):
            self.assertIn("HDX dataset name", hr.load_hdx_resource_network_phase(bad)["error"])


class TestMainPhaseAndRecord(unittest.TestCase):
    def test_the_dataset_licence_and_publisher_replace_the_generic_source_text(self):
        result = {"success": True, "source_record_override": {"name": "HDX dataset: Some (OCHA)", "url": "https://data.humdata.org/dataset/some", "licence": "CC BY-IGO", "attribution": "OCHA"}}
        record = source_record.build("load_hdx_resource", {"dataset": "some"}, result)
        self.assertEqual((record["name"], record["licence"], record["attribution"]), ("HDX dataset: Some (OCHA)", "CC BY-IGO", "OCHA"))
        self.assertIs(record["licence_checked"], False)

    def test_without_an_override_the_generic_text_says_the_licence_differs_per_dataset(self):
        record = source_record.build("load_hdx_resource", {}, {"success": True})
        self.assertIn("differs per dataset", record["licence"])

    def test_the_main_phase_adds_the_source_facts_to_the_loader_result(self):
        fetch = {"success": True, "local_path": "/tmp/a.geojson", "source_url": HOSTED, "resource": {"id": "a", "name": "a.geojson", "format": "GEOJSON"},
                 "other_resources": [], "dataset": hr.dataset_facts({"title": "Some", "name": "some", "license_title": "Creative Commons Attribution International", "archived": True})}
        with patch.object(hr, "add_layer_from_path", return_value={"success": True, "layer_name": "a"}) as loader:
            out = hr.add_hdx_resource_layer_main_thread_phase(fetch, None)
        self.assertEqual(loader.call_args.args[:3], ("/tmp/a.geojson", "a", "hdx://some/a.geojson"))      # a label, never the file address
        self.assertTrue(out["licence_note"])
        self.assertIn("archived", out["archived_note"])
        self.assertEqual(out["source_record_override"]["licence"], "Creative Commons Attribution International")

    def test_the_file_address_never_reaches_the_reply_even_when_the_loader_quotes_it(self):
        """rc21 PC run, row C30: the reply and an error message showed the full HDX file address."""
        signed = HOSTED + "?X-Amz-Signature=abc123"
        fetch = {"success": True, "local_path": "/tmp/a.geojson", "source_url": signed, "resource": {"id": "a", "name": "a.geojson", "format": "GEOJSON"}, "other_resources": [],
                 "dataset": hr.dataset_facts({"title": "Some", "name": "some", "license_title": "Creative Commons Attribution International"})}
        quoted = {"error": f"Invalid layer: {signed} -- the downloaded file could not be read."}
        with patch.object(hr, "add_layer_from_path", return_value=quoted):
            out = hr.add_hdx_resource_layer_main_thread_phase(fetch, None)
        self.assertNotIn("humdata.org/dataset/x/resource", json.dumps(out))
        self.assertNotIn("X-Amz", json.dumps(out))
        ok = {"success": True, "layer_name": "a", "note": f"from {HOSTED}"}
        with patch.object(hr, "add_layer_from_path", return_value=ok):
            out = hr.add_hdx_resource_layer_main_thread_phase(fetch, None)
        self.assertNotIn("resource/r1/download", json.dumps(out))

    def test_scrubbing_handles_nested_values_and_no_address(self):
        self.assertEqual(hr._scrub_file_address({"a": [f"x {HOSTED} y"]}, HOSTED), {"a": ["x the HDX file y"]})
        self.assertEqual(hr._scrub_file_address("keep", None), "keep")

    def test_the_label_keeps_the_extension_the_loader_needs_and_drops_the_address(self):
        self.assertEqual(hr._hosted_label("cod-ab-yem", HOSTED + "?sig=1"), "hdx://cod-ab-yem/a.geojson")

    def test_a_download_failure_message_carries_no_file_address(self):
        err = OSError("failed for " + HOSTED)
        with patch.object(hr.ht._net, "describe_download_failure", return_value=f"The download failed: {HOSTED}"):
            out = hr._scrub_file_address(f"The HDX file 'a' could not be downloaded: {hr.ht._net.describe_download_failure(err, HOSTED)}", HOSTED)
        self.assertNotIn("data.humdata.org", out)

    def test_an_error_or_an_apply_card_passes_through_unchanged(self):
        for value in ({"error": "x"}, {"status": "PREVIEW_REQUIRED"}):
            self.assertEqual(hr.add_hdx_resource_layer_main_thread_phase(value, None), value)


class TestRegistration(unittest.TestCase):
    def test_the_tool_is_registered_and_the_model_cannot_send_confirmed(self):
        from cartogen_ai.core.agent.prompts import TOOLS_SCHEMA
        spec = next(t for t in TOOLS_SCHEMA if t["function"]["name"] == "load_hdx_resource")
        self.assertEqual(set(spec["function"]["parameters"]["properties"]), {"dataset", "resource", "layer_name", "elsewhere_only", "file_in_archive"})

    def test_it_is_a_two_phase_tool_so_the_download_stays_off_the_gui_thread(self):
        from cartogen_ai.core.agent.agent_orchestrator import TWO_PHASE_TOOLS
        self.assertIn("load_hdx_resource", TWO_PHASE_TOOLS)


def cod(name, level, last="2026-01-26T00:00:00", licence="Creative Commons Attribution for Intergovernmental Organisations", resources=None):
    return {"name": name, "title": name, "cod_level": level, "last_modified": last, "license_title": licence,
            "resources": resources if resources is not None else [res("r", name + ".csv", "CSV")]}


class TestOfficialFinder(unittest.TestCase):
    def test_a_country_with_both_official_datasets_has_nothing_missing(self):
        out = hr.summarize_official("SDN", [cod("cod-ab-sdn", "cod-ab"), cod("cod-ps-sdn", "cod-ps")])
        self.assertEqual([o["name"] for o in out["official"]], ["cod-ab-sdn", "cod-ps-sdn"])
        self.assertEqual(out["missing"], [])
        self.assertEqual(out["official"][0]["use"], "fetch_hdx_admin_boundaries('SDN')")
        self.assertEqual(out["official"][1]["use"], "load_hdx_resource(dataset='cod-ps-sdn')")

    def test_a_missing_official_dataset_names_what_to_use_instead_and_never_calls_it_official(self):
        out = hr.summarize_official("YEM", [cod("cod-ab-yem", "cod-ab")])
        self.assertEqual([m["level"] for m in out["missing"]], ["cod-ps"])
        self.assertIn("ESTIMATE", out["missing"][0]["instead"])
        none = hr.summarize_official("JOR", [])
        self.assertEqual([m["level"] for m in none["missing"]], ["cod-ab", "cod-ps"])
        self.assertIn("no P-codes", none["missing"][0]["instead"])

    def test_a_global_dataset_is_flagged_and_does_not_count_as_the_countrys_own(self):
        out = hr.summarize_official("AFG", [cod("cod-ps-global", "cod-ps"), cod("cod-ab-afg", "cod-ab")])
        glob = next(o for o in out["official"] if o["name"] == "cod-ps-global")
        self.assertTrue(glob["covers_many_countries"])
        self.assertEqual([m["level"] for m in out["missing"]], ["cod-ps"])          # the global set does not stand in for a national one
        self.assertEqual(out["official"][-1]["name"], "cod-ps-global")               # country sets list before the global one

    def test_only_datasets_hdx_marks_as_cod_count_and_duplicates_are_dropped(self):
        out = hr.summarize_official("YEM", [cod("a", "something-else"), cod("b", ""), cod("cod-ab-yem", "cod-ab"), cod("cod-ab-yem", "cod-ab")])
        self.assertEqual([o["name"] for o in out["official"]], ["cod-ab-yem"])

    def test_age_is_counted_from_the_data_change_date_not_the_record_edit(self):
        from datetime import date
        item = cod("cod-ab-yem", "cod-ab")
        item["metadata_modified"] = "2026-11-30T00:00:00"                         # a recent edit of the record must not make old data look fresh
        out = hr.summarize_official("YEM", [item], today=date(2026, 12, 4))
        self.assertEqual(out["official"][0]["months_since_data_change"], 11)

    def test_a_dataset_with_no_dates_or_files_still_lists(self):
        out = hr.summarize_official("SYR", [cod("cod-ps-syr", "cod-ps", last=None, licence="", resources=[])])
        self.assertIsNone(out["official"][0]["months_since_data_change"])
        self.assertEqual(out["official"][0]["formats"], [])


class _Search(BaseHTTPRequestHandler):
    seen: ClassVar[list] = []
    results: ClassVar[list] = []

    def do_GET(self):
        _Search.seen.append(self.path)
        body = json.dumps({"success": True, "result": {"results": _Search.results}}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


class TestOfficialFinderOverHttp(unittest.TestCase):
    def _call(self, iso3, results):
        _Search.seen, _Search.results = [], results
        server = HTTPServer(("127.0.0.1", 0), _Search)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        self.addCleanup(server.server_close)
        hr.ht._LOOKUP_CACHE.clear() if hasattr(hr.ht._LOOKUP_CACHE, "clear") else None
        with patch.object(hr, "HDX_SEARCH_API", f"http://127.0.0.1:{server.server_port}/package_search"):
            return hr.find_hdx_official_datasets(iso3)

    def test_the_query_asks_only_for_cod_datasets_of_that_country_code(self):
        out = self._call("ZZA", [cod("cod-ab-zza", "cod-ab")])
        self.assertTrue(out["success"])
        self.assertIn("q=cod_level:*", _Search.seen[0])
        self.assertIn("fq=groups:zza", _Search.seen[0])
        self.assertIn("not proof", out["note"])

    def test_a_bad_country_code_is_refused_before_any_request(self):
        for bad in ("", "YE", "YEMEN", "Y3M", "../x"):
            self.assertIn("3-letter", hr.find_hdx_official_datasets(bad)["error"])

    def test_the_tool_is_registered_read_only_and_reachable(self):
        from cartogen_ai.core.agent.prompts import TOOLS_SCHEMA
        from cartogen_ai.core.tool_operations import READ, TOOL_OPERATION_TYPES
        self.assertIn("find_hdx_official_datasets", {t["function"]["name"] for t in TOOLS_SCHEMA})
        self.assertEqual(TOOL_OPERATION_TYPES["find_hdx_official_datasets"], READ)


if __name__ == "__main__":
    unittest.main()


class TestIncidentDataWaitsForApply(unittest.TestCase):
    """rc21 PC run, row C34 step 4 (2026-12-18): attacks on aid workers were plotted as points at once; the handling rules say to offer counts first."""

    PKG: ClassVar[dict] = {"name": "sudan-aid-worker-incidents", "title": "Sudan: Aid Worker Security Database incidents", "organization": {"title": "Humanitarian Outcomes", "name": "awsd"},
           "license_title": "Creative Commons Attribution for Intergovernmental Organisations", "resources": [res("r1", "incidents.geojson", "GeoJSON", size=900_000)]}

    def test_the_matcher_knows_incident_datasets_and_leaves_others_alone(self):
        self.assertTrue(hr.is_incident_dataset(self.PKG))
        self.assertTrue(hr.is_incident_dataset({"title": "Ukraine: Attacks on Health Care", "name": "x", "organization": {"title": "Insecurity Insight"}}))
        self.assertFalse(hr.is_incident_dataset({"title": "Yemen admin boundaries", "name": "cod-ab-yem", "organization": {"title": "OCHA"}}))
        self.assertFalse(hr.is_incident_dataset(None))

    def _run(self, confirmed):
        body = json.dumps({"success": True, "result": self.PKG}).encode()
        resp = type("R", (), {"__enter__": lambda s: s, "__exit__": lambda s, *a: False})()
        with patch.object(hr.ht, "_qgis_urlopen", return_value=resp), patch.object(hr.ht, "_read_capped", return_value=body), \
             patch.object(hr.ht, "_ask_threshold_bytes", return_value=50_000_000), patch.object(hr, "_prefetch_url_to_temp", return_value=("/tmp/x.geojson", True)) as fetch:
            return hr.load_hdx_resource_network_phase("sudan-aid-worker-incidents", None, confirmed), fetch

    def test_without_the_persons_apply_a_card_is_returned_and_nothing_is_downloaded(self):
        out, fetch = self._run(False)
        self.assertEqual(out["status"], "PREVIEW_REQUIRED")
        self.assertIn("Counts per area and period", out["rationale"])
        self.assertIn("Licence as HDX lists it", out["rationale"])
        self.assertTrue(out["arguments"].get("confirmed"))
        fetch.assert_not_called()

    def test_with_the_persons_apply_the_file_is_loaded(self):
        out, fetch = self._run(True)
        self.assertTrue(out.get("success"), out)
        fetch.assert_called_once()
