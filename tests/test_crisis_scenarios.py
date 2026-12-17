"""Offline checks for the live crisis scenarios (PLAN-092): the spec, the committed snapshots, the fetch-or-snapshot logic and the Do No Harm rules. No QGIS and no network: the QGIS half is
tests/test_crisis_scenarios_live.py (qgis-live-tests job)."""
import gzip
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import crisis_data as cd  # noqa: E402
import crisis_scenarios as cs  # noqa: E402

SPEC = json.loads((ROOT / "docs" / "CRISIS_SCENARIOS.json").read_text(encoding="utf-8"))
LIVE_ONLY_THEMES = {"idps", "conflict_events"}          # IOM (copyright reserved) and ACLED (terms of use): no copy of their figures in a public repository
BOUNDARY_COUNTS = {"YEM": 22, "UKR": 27, "SYR": 14, "IRQ": 18, "LBN": 8}


def snapshot_items():
    for scenario in SPEC["scenarios"]:
        for item in scenario["data"]:
            if item.get("snapshot", True):
                yield scenario, item


class TestSpec(unittest.TestCase):
    def test_ids_are_unique_and_every_recipe_exists(self):
        ids = [s["id"] for s in SPEC["scenarios"]]
        self.assertEqual(len(ids), len(set(ids)))
        for s in SPEC["scenarios"]:
            self.assertIn(s["recipe"], cs.RECIPES, s["id"])
            self.assertTrue(s["title"] and s["story"], s["id"])

    def test_every_data_kind_has_a_fetcher_a_source_line_and_a_licence(self):
        for s in SPEC["scenarios"]:
            for item in s["data"]:
                self.assertIn(item["kind"], cd.LIVE, s["id"])
                info = SPEC["sources"][item["kind"]]
                self.assertTrue(info["licence"] and info["attribution"] and info["name"], item["kind"])

    def test_the_scenarios_cover_the_crisis_areas_asked_for(self):
        isos = {s.get("iso3") for s in SPEC["scenarios"]}
        self.assertTrue({"UKR", "SYR", "YEM"} <= isos)
        self.assertGreaterEqual(len(SPEC["scenarios"]), 6)

    def test_figures_whose_licence_forbids_a_copy_are_live_only_and_have_no_snapshot(self):
        for s in SPEC["scenarios"]:
            for item in s["data"]:
                restricted = item["kind"] == "ioda" or (item["kind"] == "hapi" and item["params"]["theme"] in LIVE_ONLY_THEMES)
                if restricted:
                    self.assertFalse(item.get("snapshot", True), f"{s['id']} {item['params']}")
                    self.assertFalse((cd.CACHE_DIR / f"{cd.cache_key(item['kind'], item['params'])}.json").exists())
                else:
                    self.assertTrue(item.get("snapshot", True), f"{s['id']} {item['params']}")

    def test_ioda_says_it_is_never_stored(self):
        self.assertIn("never stored", SPEC["sources"]["ioda"]["licence"])

    def test_the_spec_and_the_cache_carry_no_personal_or_protection_wording(self):
        text = (ROOT / "docs" / "CRISIS_SCENARIOS.json").read_text(encoding="utf-8")
        self.assertIsNone(cs.SENSITIVE_WORDS.search(text.replace("no protection or beneficiary data", "")))


class TestSnapshots(unittest.TestCase):
    def test_every_snapshotted_request_has_a_snapshot_with_its_file(self):
        for scenario, item in snapshot_items():
            cached = cd.read_cache(item["kind"], item["params"])
            self.assertIsNotNone(cached, f"{scenario['id']}: {cd.cache_key(item['kind'], item['params'])}")
            self.assertTrue(cached["fetched_at"].startswith("20"))
            if item["kind"] in cd.FILE_KINDS:
                self.assertTrue(os.path.isfile(cached["payload"]["local_path"]))
                os.remove(cached["payload"]["local_path"])

    def test_facility_snapshots_hold_points_with_a_type_and_a_name_only(self):
        for s in SPEC["scenarios"]:
            if s["recipe"] != "facility_access":
                continue
            cached = cd.read_cache("hot_export", {"iso3": s["iso3"]})
            data = json.loads(Path(cached["payload"]["local_path"]).read_text(encoding="utf-8"))
            os.remove(cached["payload"]["local_path"])
            self.assertGreaterEqual(len(data["features"]), s["min_facilities"], s["id"])
            for feature in data["features"]:
                self.assertEqual(feature["geometry"]["type"], "Point")
                self.assertTrue(set(feature["properties"]) <= set(cd.FACILITY_KEEP))
                lon, lat = feature["geometry"]["coordinates"]
                self.assertTrue(-180 <= lon <= 180 and -90 <= lat <= 90)

    def test_boundary_snapshots_have_the_right_number_of_units_with_p_codes(self):
        for iso, expected in BOUNDARY_COUNTS.items():
            cached = cd.read_cache("cod_ab", {"iso3": iso})
            data = json.loads(Path(cached["payload"]["local_path"]).read_text(encoding="utf-8"))
            os.remove(cached["payload"]["local_path"])
            self.assertEqual(len(data["features"]), expected, iso)
            self.assertEqual(cached["payload"]["pcode_field"], "adm1_pcode")
            for feature in data["features"]:
                self.assertTrue(feature["properties"]["adm1_pcode"].startswith(iso[:2]), (iso, feature["properties"]))
                self.assertIn(feature["geometry"]["type"], ("Polygon", "MultiPolygon"))

    def test_the_snapshots_are_small_enough_for_the_repository(self):
        total = sum(p.stat().st_size for p in cd.CACHE_DIR.glob("*"))
        self.assertLess(total, 3 * 1024 * 1024)

    def test_hapi_snapshots_keep_the_source_of_every_figure(self):
        for scenario, item in snapshot_items():
            if item["kind"] != "hapi":
                continue
            payload = cd.read_cache("hapi", item["params"])["payload"]
            if not payload.get("no_data"):
                self.assertTrue(payload["sources"] and payload["sources"][0]["provider"], scenario["id"])


class TestAcquire(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.params = {"iso3": "LBN"}

    def good(self, params):
        return {"success": True, "answer": 1}

    def boom(self, params):
        raise OSError("connection reset")

    def test_live_answer_is_used_and_labelled_live(self):
        item = cd.acquire("hapi", self.params, "live", self.dir, live=self.good)
        self.assertEqual((item["source"], item["payload"]["answer"]), ("live", 1))

    def test_a_failing_service_falls_back_to_the_snapshot_and_says_why(self):
        cd.write_cache("hapi", self.params, {"success": True, "answer": 7}, self.dir)
        item = cd.acquire("hapi", self.params, "live", self.dir, live=self.boom)
        self.assertEqual((item["source"], item["payload"]["answer"]), ("cache", 7))
        self.assertIn("connection reset", item["note"])
        self.assertIn("snapshot taken", item["note"])

    def test_an_error_answer_counts_as_a_failure_not_as_data(self):
        cd.write_cache("hapi", self.params, {"success": True, "answer": 7}, self.dir)
        item = cd.acquire("hapi", self.params, "live", self.dir, live=lambda p: {"error": "HDX lookup failed"})
        self.assertEqual(item["source"], "cache")

    def test_cache_mode_never_calls_the_service(self):
        cd.write_cache("hapi", self.params, {"success": True, "answer": 7}, self.dir)
        item = cd.acquire("hapi", self.params, "cache", self.dir, live=self.boom)
        self.assertEqual(item["source"], "cache")
        self.assertIn("by request", item["note"])

    def test_live_only_mode_does_not_fall_back(self):
        cd.write_cache("hapi", self.params, {"success": True, "answer": 7}, self.dir)
        item = cd.acquire("hapi", self.params, "live-only", self.dir, live=self.boom)
        self.assertEqual((item["source"], item["payload"]), ("none", None))

    def test_no_live_and_no_snapshot_is_reported_not_raised(self):
        item = cd.acquire("hapi", self.params, "live", self.dir, live=self.boom)
        self.assertEqual((item["source"], item["payload"]), ("none", None))
        self.assertIn("no snapshot", item["note"])

    def test_a_plain_no_data_answer_is_a_real_live_answer(self):
        item = cd.acquire("hapi", self.params, "live", self.dir, live=lambda p: {"success": True, "no_data": True, "message": "HAPI holds no population data"})
        self.assertEqual(item["source"], "live")

    def test_an_unknown_mode_is_refused(self):
        with self.assertRaises(ValueError):
            cd.acquire("hapi", self.params, "sometimes", self.dir)

    def test_a_file_answer_round_trips_trimmed_and_gzipped(self):
        fd, path = tempfile.mkstemp(suffix=".geojson")
        os.close(fd)
        Path(path).write_text(json.dumps({"type": "FeatureCollection", "features": [
            {"type": "Feature", "properties": {"id": "node/1", "name": "Clinic", "phone": "+1 555 0100", "addr_full": "1 Main St", "operator": "Somebody", "amenity": "clinic"},
             "geometry": {"type": "Point", "coordinates": [44.123456789, 15.987654321]}}]}), encoding="utf-8")
        cd.write_cache("hot_export", {"iso3": "XXX"}, {"success": True, "local_path": path}, self.dir)
        self.assertTrue((Path(self.dir) / "hot_export__iso3-xxx.geojson.gz").is_file())
        raw = gzip.decompress((Path(self.dir) / "hot_export__iso3-xxx.geojson.gz").read_bytes()).decode()
        for secret in ("phone", "555", "Main St", "Somebody"):
            self.assertNotIn(secret, raw)
        item = cd.acquire("hot_export", {"iso3": "XXX"}, "cache", self.dir)
        data = json.loads(Path(item["payload"]["local_path"]).read_text(encoding="utf-8"))
        self.assertEqual({k: v for k, v in data["features"][0]["properties"].items() if v is not None}, {"id": "node/1", "name": "Clinic", "amenity": "clinic"})
        self.assertTrue(set(data["features"][0]["properties"]) <= set(cd.FACILITY_KEEP))
        self.assertEqual(data["features"][0]["geometry"]["coordinates"], [44.12346, 15.98765])


class TestPure(unittest.TestCase):
    def test_whitelist_drops_every_contact_field_and_turns_buildings_into_points(self):
        obj = {"features": [
            {"properties": {"name": "A", "phone": "1", "email": "a@b", "addr_street": "x", "operator": "o", "amenity": "hospital"}, "geometry": {"type": "Point", "coordinates": [1.0, 2.0]}},
            {"properties": {"name": "B", "amenity": "clinic"}, "geometry": {"type": "Polygon", "coordinates": [[[0, 0], [2, 0], [2, 2], [0, 2], [0, 0]]]}},
            {"properties": {"name": "C"}, "geometry": {"type": "LineString", "coordinates": [[0, 0], [1, 1]]}}]}
        out = cd.whitelist_facilities(obj)["features"]
        self.assertEqual(len(out), 2)
        self.assertEqual(out[1]["geometry"]["coordinates"], [1.0, 1.0])
        for feature in out:
            self.assertEqual(set(feature["properties"]), set(cd.FACILITY_KEEP))
            self.assertFalse([k for k in feature["properties"] if cs.FORBIDDEN_FIELD.search(k)])

    def test_simplify_keeps_the_ends_and_the_shape_within_tolerance(self):
        line = [(0, 0), (1, 0.001), (2, 0), (3, 2), (4, 0)]
        out = cd.simplify_line(line, 0.01)
        self.assertEqual((out[0], out[-1]), (line[0], line[-1]))
        self.assertIn((3, 2), out)
        self.assertNotIn((1, 0.001), out)
        self.assertEqual(cd.simplify_line(line, 0), line)

    def test_a_trimmed_polygon_stays_a_closed_ring(self):
        ring = [[0, 0], [1, 0.0001], [2, 0], [2, 2], [0, 2], [0, 0]]
        geom = cd.trim_geometry({"type": "Polygon", "coordinates": [ring]}, tol=0.01)
        self.assertEqual(geom["coordinates"][0][0], geom["coordinates"][0][-1])
        self.assertGreaterEqual(len(geom["coordinates"][0]), 4)

    def test_cache_keys_are_stable_and_distinguish_requests(self):
        a = cd.cache_key("hapi", {"iso3": "YEM", "theme": "food_security", "admin_level": "1"})
        self.assertEqual(a, cd.cache_key("hapi", {"admin_level": "1", "theme": "food_security", "iso3": "YEM"}))
        self.assertNotEqual(a, cd.cache_key("hapi", {"iso3": "YEM", "theme": "rainfall", "admin_level": "1"}))

    def test_bbox_string_round_trips(self):
        self.assertEqual(cd.bbox_of({"bbox": "34.0,12.0,60.0,42.0"}), [34.0, 12.0, 60.0, 42.0])
        self.assertIsNone(cd.bbox_of({}))

    def test_the_forbidden_field_pattern_catches_contact_words_and_not_harmless_ones(self):
        for bad in ("phone", "addr_full", "contact_name", "email", "operator_type", "beneficiary_id"):
            self.assertTrue(cs.FORBIDDEN_FIELD.search(bad), bad)
        for fine in ("name_en", "amenity", "healthcare", "facilities", "fac_per_1000km2", "adm1_pcode"):
            self.assertFalse(cs.FORBIDDEN_FIELD.search(fine), fine)

    def test_the_body_text_states_the_osm_caveat_and_only_computed_facts(self):
        run = type("R", (), {})()
        run.s = {"country": "Yemen"}
        run.facts = {"facilities": 4199, "units": 22, "counted": 4150, "thinnest": ["Al Jawf", 0.1], "densest": ["Amanat Al Asimah", 40.0],
                     "overlays": {"food_security": {"period": ["2025-12-01", "2026-05-31"], "source": "cache"}}, "earthquakes": 0}
        text = cs.body_text(run)
        for part in ("4,199", "Al Jawf", "thin OpenStreetMap mapping", "Food security from OCHA HAPI", "0 earthquake"):
            self.assertIn(part, text)

    def test_the_attribution_file_names_every_source_and_the_skipped_ones(self):
        out = Path(tempfile.mkdtemp())
        run = cs.Scenario(SPEC, SPEC["scenarios"][0], out, "cache", None)
        run.provenance = [{"kind": "hot_export", "name": "Health Facilities", "source": "cache", "fetched_at": "2026-12-17T00:00:00Z", "licence": "ODbL", "attribution": "(c) OpenStreetMap contributors",
                           "url": "https://x", "note": "snapshot", "original_sources": []},
                          {"kind": "hapi", "name": "HAPI", "source": "live", "fetched_at": "x", "licence": "per dataset", "attribution": "OCHA", "url": "", "note": "",
                           "original_sources": [{"dataset": "IPC", "provider": "IPC", "data_updated": "2026-12-15", "hdx_link": "https://h"}]}]
        run.facts["skipped"] = ["hapi idps: no answer"]
        cs.write_attribution(run)
        text = (out / SPEC["scenarios"][0]["id"] / "ATTRIBUTION.md").read_text(encoding="utf-8")
        for part in ("OpenStreetMap contributors", "ODbL", "original dataset: IPC", "no snapshot is kept", "hapi idps", "verify before use"):
            self.assertIn(part, text)


class TestBootKeepsTheApplicationAlive(unittest.TestCase):
    def test_main_keeps_the_qgis_application_object(self):
        """Dropping boot_qgis()'s return value freed QgsApplication at once; the first QgsProject.instance().clear() then crashed with an access violation on Windows QGIS 4.2.3
        (2026-12-17). Linux CI cannot see it, so the source is checked."""
        import re
        text = (ROOT / "tools" / "crisis_scenarios.py").read_text(encoding="utf-8")
        self.assertIsNone(re.search(r"^\s*rsh\.boot_qgis\(\)\s*$", text, re.M), "boot_qgis() result must be kept")
        self.assertRegex(text, r"app = rsh\.boot_qgis\(\)")
        self.assertIn("app.exitQgis()", text)


if __name__ == "__main__":
    unittest.main()
