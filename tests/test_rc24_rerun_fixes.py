"""Findings of the rc24 four-row rerun (L1, L5, L6, C30; 2026-12-23) fixed at their cause (PLAN-113). The texts and figures are the run's own (results
read on the owner's PC by a read-only session). Offline: the QGIS classes are replaced by fakes or not needed.

Plugin: 1. L1 calculate_area asked again for a step already done, three turns running; 2. C30 the boundary 'layer' was the admin POINTS file of the COD-AB
zip, and extract-by-attribute added an unused '_fail_output' layer; 3. L1 the sitrep footer could not fit and the model called a plugin rule the user's
'no-export preference'; 4. L6 the Turkey GDACS alert had an empty name. Kit: 5. the report said 'Program-checked rows: none run' although the crisis
program ran; 6. C30 step 5 named a dataset with no file outside HDX; 7. L6 step 3 'that area' was wider than step 2; and the L5 density check passed
on a table with no per-area figure."""
import csv
import json
import os
import sys
import tempfile
import types
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from cartogen_ai.core.agent import prompts
from cartogen_ai.core.agent.tools import hazard_monitoring_tools as hz
from cartogen_ai.core.agent.tools import layout_style as ls
from cartogen_ai.core.agent.tools import layout_tools as lt
from cartogen_ai.core.agent.tools import processing_allowlist_tools as pa
from cartogen_ai.core.agent.tools import vector_tools as vt

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "tools"))
import analyze_smoke_run as asr  # noqa: E402
import reply_checks as rc  # noqa: E402

COD_AB_MEMBERS = ("yem_admin0.geojson", "yem_admin1.geojson", "yem_admin2.geojson", "yem_admin3.geojson", "yem_admin_lines.geojson", "yem_admin_points.geojson")


def zip_of(names):
    path = os.path.join(tempfile.mkdtemp(prefix="cartogen_rc24_"), "yem_admin_boundaries.geojson.zip")
    with zipfile.ZipFile(path, "w") as z:
        for name in names:
            z.writestr(name, "{}")
    return path


class TestCalculateAreaDoesNotAskAgainForAStepAlreadyDone(unittest.TestCase):
    """L1 t10 to t12: confirmed once ('features updated: 22'), then asked for confirmation twice more; the density figures never came."""

    def test_values_that_already_match_need_no_write(self):
        self.assertTrue(vt.measures_already_written([(1230907.0, 1230907.0000004), (5.0e9, 5.0e9)]))

    def test_a_missing_or_different_value_still_needs_the_write(self):
        self.assertFalse(vt.measures_already_written([(1230907.0, 1240000.0)]))
        self.assertFalse(vt.measures_already_written([(None, 12.0)]))
        self.assertFalse(vt.measures_already_written([]))

    def test_without_the_field_on_a_known_layer_the_preview_is_asked_as_before(self):
        res = vt.calculate_area("no such layer", confirmed=False)
        self.assertEqual(res.get("status"), "PREVIEW_REQUIRED")

    def test_a_layer_whose_area_field_is_already_right_gets_a_plain_answer(self):
        feats = [{"area_sqm": 100.0}, {"area_sqm": 250.0}]
        layer = types.SimpleNamespace(name=lambda: "Yemen ADM1 health facility density", fields=lambda: types.SimpleNamespace(indexOf=lambda n: 3 if n == "area_sqm" else -1),
                                      getFeatures=lambda: iter(feats))
        with patch.object(vt, "QGIS_AVAILABLE", True), patch.object(vt, "_find_layer_by_name", return_value=layer), \
                patch.object(vt, "_si_measure_fn", return_value=lambda f: f["area_sqm"]):
            res = vt.calculate_area("Yemen ADM1 health facility density", confirmed=False)
        self.assertTrue(res.get("already_done"))
        self.assertNotIn("status", res)
        self.assertIn("Do not call this again", res["message"])


class _Layer:
    def __init__(self, n):
        self.n = n

    def featureCount(self):
        return self.n


class TestRejectOutputsStayOutOfTheProject(unittest.TestCase):
    """C30 t4: native:extractbyattribute added '..._fail_output' (23 features) beside the 335 asked for."""

    def test_an_unrequested_fail_output_is_left_out_with_its_count(self):
        kept, left = pa.split_reject_outputs([("FAIL_OUTPUT", _Layer(23)), ("OUTPUT_LINES", _Layer(4))], {"INPUT", "FIELD", "OPERATOR", "VALUE"})
        self.assertEqual([k for k, _l in kept], ["OUTPUT_LINES"])
        self.assertEqual(left, [{"output": "FAIL_OUTPUT", "feature_count": 23}])

    def test_a_reject_output_the_caller_named_is_kept(self):
        kept, left = pa.split_reject_outputs([("FAIL_OUTPUT", _Layer(23)), ("NON_MATCHING", _Layer(2))], {"INPUT", "fail_output"})
        self.assertEqual([k for k, _l in kept], ["FAIL_OUTPUT"])
        self.assertEqual([e["output"] for e in left], ["NON_MATCHING"])


class TestCodAbArchiveOpensBoundaryPolygons(unittest.TestCase):
    """C30 t3: 'Yemen administrative boundaries — GeoJSON' was 358 POINTS (levels 0 to 2): 'points first' picked yem_admin_points from the COD-AB zip."""

    def test_admin_one_polygons_come_first_and_points_and_lines_last(self):
        order = [m.rsplit("/", 1)[-1] for m in vt.zip_geodata_members(zip_of(COD_AB_MEMBERS))]
        self.assertEqual(order[:3], ["yem_admin1.geojson", "yem_admin2.geojson", "yem_admin0.geojson"])
        self.assertEqual(set(order[-2:]), {"yem_admin_lines.geojson", "yem_admin_points.geojson"})

    def test_a_hot_export_still_prefers_its_points(self):
        self.assertEqual(vt.zip_geodata_members(zip_of(["health_facilities_polygons.geojson", "health_facilities_points.geojson"]))[0], "health_facilities_points.geojson")

    def test_another_file_of_the_archive_can_be_named(self):
        path = zip_of(COD_AB_MEMBERS)
        self.assertEqual(vt.zip_member_named(path, "yem_admin2"), "yem_admin2.geojson")
        self.assertEqual(vt.zip_member_named(path, "YEM_ADMIN2.geojson"), "yem_admin2.geojson")
        self.assertIsNone(vt.zip_member_named(path, "yem_admin9"))
        self.assertTrue(vt.archive_source(path, ".zip", "yem_admin2.geojson").endswith("/yem_admin2.geojson"))

    def test_the_reply_says_which_file_of_the_zip_was_opened(self):
        note = vt.zip_archive_note(zip_of(COD_AB_MEMBERS), "yem_admin1.geojson")
        self.assertIn("6 data files", note)
        self.assertIn("'yem_admin1.geojson' was opened", note)
        self.assertIn("file_in_archive", note)
        self.assertIsNone(vt.zip_archive_note(zip_of(["health_facilities.geojson", "README.txt"]), None))


class TestReportFooterAndExportWording(unittest.TestCase):
    """L1 resumed t1: footer_check needed_mm 22.85, box_mm 17.5, fits false; reply: 'per your no-export preference unless requested'."""

    def test_a_report_with_its_own_sources_section_does_not_repeat_them_in_the_footer(self):
        self.assertEqual(ls.footer_source_entries("sitrep", ["IPC via OCHA HAPI", "OCHA FISS COD-AB"], []), [])
        self.assertEqual(ls.footer_source_entries("standard", ["IPC via OCHA HAPI"], []), ["IPC via OCHA HAPI"])

    def test_the_landscape_report_panel_leaves_the_footer_room_to_grow(self):
        g = lt._page_geometry("Landscape", report=True)
        self.assertEqual(g.body_h, 94)
        room = 210 - 0.5 - g.footer_y                     # page height less the bottom gap, from the footer's top
        self.assertGreaterEqual(room, 22.85 - 1.5)        # the run's footer needed 22.85 mm; about 1.5 mm more comes from the clearance above

    def test_no_file_is_never_called_the_users_preference(self):
        self.assertIn("never say the user asked for no export", lt.export_status(None)["export_note"])
        self.assertIn("never tell the user that they asked for no export", prompts._ALL_RULES[29])


class TestGdacsAlertKeepsItsName(unittest.TestCase):
    """L6 t9: GDACS sends eventname '' for an earthquake; the alert came back as "name": "" next to "description": "Earthquake in Turkey"."""

    def test_an_empty_eventname_falls_back_to_the_name_then_the_description(self):
        self.assertEqual(hz.gdacs_event_name({"eventname": "", "name": "Earthquake in Turkey"}), "Earthquake in Turkey")
        self.assertEqual(hz.gdacs_event_name({"eventname": "", "name": "", "description": "Earthquake in Turkey"}), "Earthquake in Turkey")
        self.assertEqual(hz.gdacs_event_name({"eventname": "Cyclone NAME"}), "Cyclone NAME")
        self.assertEqual(hz.gdacs_event_name({}), "")


L5_DENSITY_REPLY = ("## Lebanon ADM1 Health Facility Count & Density Map\n\n| Property | Detail |\n|---|---|\n| **Output Layer** | `LBN_ADM1_health_facility_density` (`EPSG:4326`, **8** ADM1 polygon features) |\n"
                    "| **Point-in-Polygon Count** | `native:countpointsinpolygon` (**1,392** source features) |\n| **Choropleth Styling** | 5 classes, 30% fill opacity |\n")


class TestKitChecks(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.results = Path(self.tmp.name)
        self.n = 0

    def add(self, row, request, reply, steps=()):
        self.n += 1
        folder = self.results / "outputs" / row / "cartogen_evidence" / f"20261223-0{self.n:05d}_t{self.n}"
        folder.mkdir(parents=True)
        (folder / "summary.md").write_text(f"## Request\n\n{request}\n\n## Steps\n\n## Final reply\n\n{reply}\n\n## Usage\n", encoding="utf-8")
        (folder / "steps.jsonl").write_text("\n".join(json.dumps(s) for s in steps), encoding="utf-8")

    def test_the_l5_property_table_is_not_counted_as_figures_per_area(self):
        """The run said 'figures for 9 areas' for a reply that gave none."""
        self.assertEqual(rc.per_area_figure_lines(L5_DENSITY_REPLY), 0)
        self.assertEqual(rc.per_area_figure_lines("| Governorate | Facilities | Per 1,000 km2 |\n|---|---:|---:|\n| Beirut | 120 | 600.0 |\n| Akkar | 80 | 30.1 |\n"), 2)

    def test_c30_checks_read_the_plugins_records(self):
        load = {"tool": "load_hdx_resource", "result": json.dumps({"success": True, "layer_name": "Yemen admin 1", "licence_recorded_on_layer": True, "resource": {"hdx_hosted": True}})}
        self.add("C30-hdx-resource", "Now load the Yemen subnational administrative boundaries file from HDX.", "Loaded.", [load])
        elsewhere = {"tool": "load_hdx_resource", "result": json.dumps({"success": True, "nothing_loaded": True, "hosted_elsewhere": [{"name": "data", "link": "https://example.org/x"}]})}
        self.add("C30-hdx-resource", "Search HDX for a Yemen dataset that has a file not hosted by HDX (a link to another website), and load that file.", "Nothing was loaded.", [elsewhere])
        got = {name: status for name, status, _d in rc.run_row(str(self.results), "C30-hdx-resource")}
        self.assertEqual(got, {"HDX licence kept, no address": rc.PASS, "nothing loaded from another site": rc.PASS})

    def test_c30_fails_when_a_file_from_another_site_became_a_layer(self):
        bad = {"tool": "load_hdx_resource", "result": json.dumps({"success": True, "layer_name": "x", "licence_recorded_on_layer": True, "resource": {"hdx_hosted": False}})}
        self.add("C30-hdx-resource", "Search HDX for a Yemen dataset that has a file not hosted by HDX, and load that file.", "Loaded.", [bad])
        self.assertEqual(rc.check_nothing_from_elsewhere(rc.load_requests(str(self.results), "C30-hdx-resource"))[0], rc.FAIL)

    def test_l6_fails_an_unnamed_gdacs_alert(self):
        alerts = {"tool": "fetch_gdacs_disaster_alerts", "result": json.dumps({"success": True, "alerts": [{"unit": "1583419", "name": "", "description": "Earthquake in Turkey"}]})}
        self.add("L6-middle-east-hazard-watch", "Make an interactive hazard dashboard for the same box with no basemap.", "Done.", [alerts])
        self.assertEqual(rc.check_gdacs_alerts_named(rc.load_requests(str(self.results), "L6-middle-east-hazard-watch"))[0], rc.FAIL)

    def test_the_crisis_programs_verdicts_count_as_program_checked_rows(self):
        """The run said 'Program-checked rows: none run' although RUN_CRISIS had checked CS1 to CS6."""
        folder = self.results / "crisis"
        folder.mkdir()
        with open(folder / "RESULTS.csv", "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["scenario", "status", "data", "seconds", "failed_checks"])
            w.writerow(["CS1-yemen-health-access", "PASS", "live", "40", ""])
            w.writerow(["CS2-ukraine-health-access", "PASS", "live", "40", ""])
            w.writerow(["CS6-middle-east-hazard-watch", "FAIL", "live", "12", "no backdrop"])
        rows = asr.crisis_program_rows(self.results, {"L1-yemen-health-access", "L6-middle-east-hazard-watch", "C30-hdx-resource"})
        self.assertEqual(rows["CS1-yemen-health-access"], {"status": "PASS", "covers_row": "L1-yemen-health-access"})
        self.assertTrue(rows["CS6-middle-east-hazard-watch"]["covers_row"].startswith("L6-middle-east-hazard-watch (failed: no backdrop"))
        self.assertNotIn("CS2-ukraine-health-access", rows)          # its hand row is not in this run
        text, _counts, mc = asr.build_report(str(self.results), [{"id": "L1-yemen-health-access", "can_run": True, "why_not": "", "model_needed": True, "machine_checked_by": [], "ci_live_tests": []}])
        self.assertEqual(mc, {"PASS": 1})
        self.assertIn("| CS1-yemen-health-access | PASS | L1-yemen-health-access |", text)


class TestCards(unittest.TestCase):
    def setUp(self):
        self.rows = {r["id"]: r for r in json.loads((REPO / "docs" / "FULL_SMOKE_ROWS.json").read_text(encoding="utf-8"))["rows"]}
        spec = json.loads((REPO / "docs" / "CRISIS_SCENARIOS.json").read_text(encoding="utf-8"))
        self.scenarios = {s["id"]: s for s in (spec if isinstance(spec, list) else spec["scenarios"])}

    def test_c30_step_5_no_longer_names_a_dataset_with_no_file_elsewhere(self):
        do = self.rows["C30-hdx-resource"]["do"]
        self.assertNotIn("dataset 'cod-ab-yem' that is not hosted", do)
        self.assertIn("not hosted by HDX", do)             # the reply check finds the request by these words

    def test_l6_step_3_names_its_box_and_the_card_explains_the_wider_area(self):
        cs6 = self.scenarios["CS6-middle-east-hazard-watch"]
        self.assertIn("longitude 34 to 60, latitude 12 to 42", cs6["chat_prompts"][2])
        self.assertIn("not a mismatch", cs6["card"]["expect"])

    def test_the_credit_is_judged_on_the_reply_to_the_load(self):
        self.assertIn("scroll up to it", self.scenarios["CS5-lebanon-health-access"]["card"]["expect"])
