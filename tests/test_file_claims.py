"""v5 Haiku run of 2027-01-02, row C47A: the reply named three atlas PDFs that were never written. Offline."""
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from cartogen_ai.core.agent import file_claims as fc


class TestAResultThatListsMissingFilesFails(unittest.TestCase):
    def test_missing_or_empty_files_turn_success_into_a_named_failure(self):
        folder = tempfile.mkdtemp(prefix="cartogen_fc_")
        good = os.path.join(folder, "District_1.pdf")
        Path(good).write_bytes(b"%PDF-1.7 x")
        empty = os.path.join(folder, "District_2.pdf")
        Path(empty).write_bytes(b"")
        gone = os.path.join(folder, "District_3.pdf")
        result = {"success": True, "output_files": [good, empty, gone], "output_directory": folder}
        fc.check_result_files("export_layout_atlas", result)
        self.assertFalse(result["success"])
        self.assertEqual(result["missing_files"], [empty, gone])
        self.assertIn("not on disk", result["error"])

    def test_a_result_whose_files_are_there_or_that_failed_is_left_alone(self):
        folder = tempfile.mkdtemp(prefix="cartogen_fc_")
        good = os.path.join(folder, "map.png")
        Path(good).write_bytes(b"png")
        ok = {"success": True, "output_path": good}
        self.assertEqual(fc.check_result_files("print_map", dict(ok)), ok)
        failed = {"success": False, "error": "x", "output_path": os.path.join(folder, "nope.pdf")}
        self.assertEqual(fc.check_result_files("print_map", dict(failed)), failed)
        self.assertEqual(fc.missing_outputs({"success": True, "output_path": "memory_layer_name"}), [])


class TestTheReplyIsCheckedAgainstTheDisk(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="cartogen_home_")
        os.makedirs(os.path.join(self.home, "exports"))
        Path(self.home, "exports", "smoke_admin.csv").write_text("a,b\n1,2\n", encoding="utf-8")

    def test_the_c47a_reply_gets_a_banner_naming_the_three_pages(self):
        reply = "I exported 3 A3 landscape PDFs, one per district: District_1.pdf, District_2.pdf, District_3.pdf."
        out = fc.apply_missing_files_banner(reply, evidence="", project_home=self.home)
        self.assertTrue(out.startswith("\u26a0\ufe0f **Not on disk:**"), out)
        for name in ("District_1.pdf", "District_2.pdf", "District_3.pdf"):
            self.assertIn(name, out.split("\n\n")[0])

    def test_a_file_that_is_there_passes_by_name_or_by_path(self):
        self.assertEqual(fc.missing_named_files("Exported smoke_admin to smoke_admin.csv.", project_home=self.home), [])
        path = os.path.join(self.home, "exports", "smoke_admin.csv")
        self.assertEqual(fc.missing_named_files(f"Saved to {path}.", project_home=""), [])
        other = tempfile.mkdtemp(prefix="cartogen_other_")
        Path(other, "buffer.gpkg").write_bytes(b"gpkg")
        self.assertEqual(fc.missing_named_files("Wrote buffer.gpkg.", evidence=f'{{"output_path": "{os.path.join(other, "buffer.gpkg")}"}}'), [])

    def test_denials_questions_and_offers_are_not_claims(self):
        for text in ("The file gone.gpkg does not exist, so nothing was added.", "Should I export it as report.pdf?",
                     "I can save it as districts.gpkg if you want.", "Couldn't add smoke_admin: gone.gpkg is missing.",
                     "Loaded the layer from https://example.org/data/test.geojson."):
            self.assertEqual(fc.missing_named_files(text, project_home=self.home), [], text)

    def test_the_banner_is_added_once_and_not_to_a_stop_message(self):
        reply = "I exported the map to flood.pdf."
        once = fc.apply_missing_files_banner(reply, project_home=self.home)
        self.assertEqual(fc.apply_missing_files_banner(once, project_home=self.home), once)
        stopped = "[Agent stopped] Stopped by user. Done so far: export to flood.pdf"
        self.assertEqual(fc.apply_missing_files_banner(stopped, project_home=self.home), stopped)

    def test_the_hooks_are_in_place(self):
        root = Path(__file__).resolve().parents[1] / "src" / "cartogen_ai" / "core" / "agent"
        self.assertIn("check_result_files(name, result)", (root / "result_gate.py").read_text(encoding="utf-8"))
        self.assertIn("file_claims.apply_missing_files_banner(final_text", (root / "agent_orchestrator.py").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
