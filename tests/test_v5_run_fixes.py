"""Fixes from the v5 Haiku run of 2027-01-02 (PLAN-131) that its evidence supports: a page map needs a print layout (C47A: no layout existed), and a results
file written again is not a list of problems (REPORT.md listed the repeats). Offline."""
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tools"))

from cartogen_ai.core.agent import output_router, task_matcher  # noqa: E402


class TestAPageMapNeedsAPrintLayout(unittest.TestCase):
    """C47A: 'an A3 landscape map ... with the sources ... and export it as PDF' was met by print_map's PNG of the map view, with no layout to open."""

    QUERY = "Make an A3 landscape map of the districts with the sources OpenStreetMap, OCHA via HDX and WorldPop, and export it as PDF."

    def contract(self, query):
        return task_matcher.output_contract({"id": "t", "out": "layout", "tools": []}, query)

    def test_a_picture_of_the_map_view_does_not_deliver_a_page(self):
        c = self.contract(self.QUERY)
        self.assertEqual(c["render"], ["create_print_layout"])
        self.assertFalse(output_router.satisfied(c, ["print_map"]))
        self.assertTrue(output_router.satisfied(c, ["create_print_layout"]))
        follow = output_router.followup_instruction(c, ["print_map"])
        self.assertIn("call create_print_layout now", follow)
        self.assertIn("a PDF file", follow)

    def test_a_plain_picture_request_still_takes_print_map(self):
        c = self.contract("Export the map view as a PNG")
        self.assertIn("print_map", c["render"])
        self.assertTrue(output_router.satisfied(c, ["print_map"]))

    def test_an_atlas_or_a_layout_export_delivers_a_layout(self):
        c = self.contract("Export an atlas of the districts as PDF, one page per district")
        self.assertTrue(output_router.satisfied(c, ["export_layout_atlas"]))
        self.assertTrue(output_router.satisfied(self.contract(self.QUERY), ["export_layout"]))

    def test_the_named_file_type(self):
        self.assertEqual(output_router.named_format("export it as JPEG please"), ".jpg")
        self.assertIsNone(output_router.named_format("make a map"))


class TestRepeatedVerdictsAreNotProblems(unittest.TestCase):
    def test_only_a_second_different_verdict_is_listed(self):
        import run_hygiene
        import smoke_cards as sc
        results = tempfile.mkdtemp(prefix="cartogen_results_")
        for row, status in (("A", "PASS"), ("A", "PASS"), ("B", "PARTIAL"), ("B", "FAIL")):
            sc.append_result(results, {"row": row, "status": status, "note": "n", "started": 1, "finished": 2, "seconds": 1, "evidence_error": ""})
        self.assertEqual(run_hygiene.conflicting_rows(results), ["B"])
        self.assertEqual(run_hygiene.conflicting_rows(tempfile.mkdtemp()), [])
        self.assertIn("B", run_hygiene.problems_section(results, duplicates=["B"]))


if __name__ == "__main__":
    unittest.main()
