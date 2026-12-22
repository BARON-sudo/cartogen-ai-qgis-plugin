"""tools/reply_checks.py: the program's own judgement of the live crisis rows' replies (offline). The texts are the real ones of the Haiku L1-L6 run of 2026-12-20 (shortened), where all three
checks failed and nobody noticed: the HOT load reply did not credit OpenStreetMap contributors, the density step gave no figures, and the HAPI figures were never joined to the boundaries."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import reply_checks as rc

HOT_LOAD = "Load the OpenStreetMap health facilities of Lebanon from HDX, the HOT export."
DENSITY = "Count the health facilities per admin 1 area in Lebanon and show facilities per 1,000 square kilometres as a density map."
HAPI = "Show displaced people (IDPs) for Iraq by governorate from HAPI."
BAD_HOT_REPLY = "## Lebanon health facilities loaded\n\n| Property | Result |\n|---|---|\n| Features | **1,392** |\n| Source | HOT / OpenStreetMap via HDX |\n| Licence | ODbL 1.0 |\n"
GOOD_HOT_REPLY = BAD_HOT_REPLY + "\nContains data from OpenStreetMap contributors, licensed under the ODbL 1.0; exported by the Humanitarian OpenStreetMap Team (HOT).\n"
TABLE = "| Governorate | Facilities | Per 1,000 km2 |\n|---|---:|---:|\n| Baghdad | 2,390 | 468.6 |\n| Kerbala | 841 | 166.0 |\n| Erbil | 1,420 | 98.5 |\n"


class TestReplyChecks(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.results = Path(self.tmp.name)
        self.n = 0

    def add(self, row, request, reply, steps=()):
        self.n += 1
        folder = self.results / "outputs" / row / "cartogen_evidence" / f"20261220-0{self.n:05d}_t{self.n}"
        folder.mkdir(parents=True)
        (folder / "summary.md").write_text(f"# Evidence for one request\n\n## Request\n\n{request}\n\n## Steps\n\n| # | Tool |\n\n## Final reply\n\n{reply}\n\n## Usage\n\nThis turn: 1 call\n", encoding="utf-8")
        (folder / "steps.jsonl").write_text("\n".join(json.dumps(s) for s in steps), encoding="utf-8")

    def statuses(self, row):
        return {name: status for name, status, _detail in rc.run_row(str(self.results), row)}

    def test_the_hot_reply_without_the_contributors_wording_fails_and_with_it_passes(self):
        self.add("L5-x", HOT_LOAD, BAD_HOT_REPLY)
        self.assertEqual(self.statuses("L5-x")["HOT credit"], rc.FAIL)
        self.add("L5-x", HOT_LOAD, GOOD_HOT_REPLY)                      # a later attempt of the same request is the one that counts
        self.assertEqual(self.statuses("L5-x")["HOT credit"], rc.PASS)

    def test_a_file_address_in_the_hot_reply_fails_it(self):
        self.add("L5-x", HOT_LOAD, GOOD_HOT_REPLY + "\nFile: https://s3.amazonaws.com/hot/lbn_health.gpkg\n")
        status, detail = rc.check_hot_credit(rc.load_requests(str(self.results), "L5-x"))
        self.assertEqual(status, rc.FAIL)
        self.assertIn("download address", detail)

    def test_a_path_to_the_saved_file_on_this_computer_is_not_a_download_address(self):
        """rc22 main rerun (2026-12-21/22), L3 to L5: the reply named the output folder on the PC; that is allowed, a download link is not (PLAN-111)."""
        for local in ("Saved to C:\\rc21test\\L5-x\\data\\lbn_health.csv", "[lbn_health.csv](file:///C:/rc21test/L5-x/data/lbn_health.csv)"):
            self.add("L5-x", HOT_LOAD, GOOD_HOT_REPLY + "\n" + local + "\n")
            status, detail = rc.check_hot_credit(rc.load_requests(str(self.results), "L5-x"))
            self.assertEqual(status, rc.PASS, (local, detail))

    def test_a_download_address_in_the_follow_up_turn_fails_it(self):
        self.add("L3-x", HOT_LOAD, "The health-facility export is ready for confirmation.")
        self.add("L3-x", "[Continuing my earlier request] The step I just confirmed has finished.\n\nOriginal request: " + HOT_LOAD,
                 GOOD_HOT_REPLY + "\nDownloaded from https://s3.amazonaws.com/production-raw-data-api/syr_health.zip\n")
        status, detail = rc.check_hot_credit(rc.load_requests(str(self.results), "L3-x"))
        self.assertEqual(status, rc.FAIL)
        self.assertIn("download address", detail)

    def test_density_figures_may_come_in_the_follow_up_turn_after_a_confirmed_step(self):
        self.add("L4-x", DENSITY, "The density field calculation is ready for confirmation in QGIS.")
        self.assertEqual(self.statuses("L4-x")["density figures per area"], rc.FAIL)
        self.add("L4-x", "[Continuing my earlier request] The step `field_calculator` I just confirmed has finished.\n\nOriginal request: " + DENSITY, TABLE)
        self.assertEqual(self.statuses("L4-x")["density figures per area"], rc.PASS)

    def test_a_row_that_never_sent_a_request_is_not_run_not_failed(self):
        self.add("L4-x", "Download the admin 1 boundaries for Iraq from HDX with P-codes.", "Loaded.")
        got = self.statuses("L4-x")
        self.assertEqual((got["HOT credit"], got["density figures per area"], got["HAPI join, source and date"]), (rc.NOT_RUN,) * 3)

    def hapi_step(self, **result):
        base = {"success": True, "period_end": "2025-12-31", "sources": [{"provider": "International Organization for Migration (IOM)", "dataset": "Global IOM DTM"}]}
        base.update(result)
        return {"tool": "fetch_hapi_data", "result": json.dumps(base)}

    def test_a_hapi_table_with_no_boundary_join_fails_whatever_the_reply_says(self):
        self.add("L4-x", HAPI, "All 18 governorates matched by name. Source IOM, 2025-12-31.", [self.hapi_step(joined_to=None, hint="No polygon layer in the project carries these area codes")])
        status, detail = rc.check_hapi_join(rc.load_requests(str(self.results), "L4-x"))
        self.assertEqual(status, rc.FAIL)
        self.assertIn("not joined", detail)

    def test_a_joined_hapi_reply_must_say_how_many_matched_the_source_and_the_date(self):
        steps = [self.hapi_step(joined_to="IRQ_ADM1_boundary_hdx", join_field="adm1_srcid", areas_matched=18, areas_in_data=18)]
        self.add("L4-x", HAPI, "Mapped the IDPs.", steps)
        self.assertEqual(self.statuses("L4-x")["HAPI join, source and date"], rc.FAIL)
        self.add("L4-x", HAPI, "All 18 governorates matched on adm1_srcid. Source: IOM Displacement Tracking Matrix via HAPI, as of 2025-12-31.", steps)
        self.assertEqual(self.statuses("L4-x")["HAPI join, source and date"], rc.PASS)

    def test_other_rows_get_no_checks_and_the_section_is_empty_without_live_rows(self):
        self.assertEqual(rc.run_row(str(self.results), "C1-x"), [])
        # since the rc24 rerun (PLAN-113) L6 has a GDACS check; with no request recorded it is NOT RUN, not a failure
        self.assertEqual([(n, st) for n, st, _d in rc.run_row(str(self.results), "L6-middle-east-hazard-watch")], [("GDACS alerts named", rc.NOT_RUN)])
        self.assertEqual(rc.section(str(self.results), ["C1-x"]), "")
        self.add("L5-x", HOT_LOAD, BAD_HOT_REPLY)
        self.assertIn("| L5-x | HOT credit | FAIL |", rc.section(str(self.results), ["L5-x"]))


if __name__ == "__main__":
    unittest.main()
