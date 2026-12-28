"""Fixes from the 1.20.1 Haiku computer-use run of 2026-12-28 (PLAN-131), the parts that run without QGIS: a question about the past names no
output, a map with a page size or an image format is a layout, rule 45 builds a clearly asked map, the result card says where a layer is kept, the
learned provider reads as history, and the test kit keeps the plugin's log across an unload, files evidence in the row's own folder and sets the
C47A filter itself."""
import json
import sys
import tempfile
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tools"))

from cartogen_ai.core.agent import task_matcher  # noqa: E402
from cartogen_ai.core.agent.prompts import _ALL_RULES as RULES  # noqa: E402
from cartogen_ai.core.ui import result_model as rm  # noqa: E402


class TestQuestionsAreNotRequests(unittest.TestCase):
    def test_a_question_about_the_past_names_no_output(self):
        for query in ("Did you export my map to PDF yesterday?", "Have you exported the camps to GeoPackage?",
                      "Was the CSV written?", "Is the export finished?"):
            self.assertIsNone(task_matcher.output_override(query), query)

    def test_a_request_still_names_its_output(self):
        self.assertEqual(task_matcher.output_override("Export the roads to GeoPackage"), "dataset")
        self.assertEqual(task_matcher.output_override("Can you export the sites to CSV?"), "dataset")

    def test_a_map_with_a_page_size_or_an_image_format_is_a_layout(self):
        for query in ("Make an A4 landscape map of the Jordan governorates and export it as PDF",
                      "Make an A4 map of smoke_points and export it as PNG",
                      "Make the same map on A3 landscape and export it as PDF",
                      "Export the layout to PDF"):
            self.assertEqual(task_matcher.output_override(query), "layout", query)

    def test_the_question_gets_no_explicit_contract(self):
        entry = {"id": "t", "out": "dataset", "tools": []}
        self.assertFalse(task_matcher.output_contract(entry, "Did you export my map to PDF yesterday?").get("explicit"))


class TestRule45BuildsAClearMap(unittest.TestCase):
    def test_a_named_layer_and_page_size_is_clear_enough(self):
        text = RULES[45]
        self.assertIn("A4 PNG map of the sites", text)
        self.assertIn("do not stop to ask", text)


class TestTheCardSaysWhereTheLayerIsKept(unittest.TestCase):
    def receipt(self, storage, saved):
        return {"outcome": "succeeded", "action": "added_layer", "layer_name": "buffer", "feature_count": 3, "storage": storage,
                "checks": {"source_exists": True, "reopened_ok": True, "project_saved": saved}}

    def test_a_file_in_the_folder_of_a_project_with_unsaved_changes(self):
        self.assertIn(("plain", rm.UNSAVED_PROJECT_LINE), rm.lines(self.receipt("project_folder", False)))

    def test_a_file_outside_the_project_folder(self):
        self.assertIn(("plain", rm.EXTERNAL_LINE), rm.lines(self.receipt("external", True)))

    def test_a_saved_project_still_reads_verified(self):
        self.assertIn(("verified", "Project source: verified & saved"), rm.lines(self.receipt("project_folder", True)))


class TestLearnedProviderReadsAsHistory(unittest.TestCase):
    def test_the_note_says_it_is_not_the_connection_in_use(self):
        from cartogen_ai.core.agent.memory import SpatialMemoryManager
        from cartogen_ai.core.services import learning
        memory = SpatialMemoryManager()
        for _ in range(6):
            learning.record_provider_usage(memory, "gemini")
        learning.maybe_infer_preferences(memory)
        value = memory.get_global_notes()[f"{learning.PREF_PREFIX}preferred_provider"]
        self.assertIn("not the connection in use", value)
        memory.clear_global_notes()


class TestKitKeepsThePluginLog(unittest.TestCase):
    def setUp(self):
        import collect_evidence as ce
        self.ce = ce
        self.saved = dict(ce._STATE)
        self.addCleanup(lambda: (ce._STATE.clear(), ce._STATE.update(self.saved)))
        ce._STATE["buffers"] = []
        real = sys.modules.get("cartogen_ai.core.logger")
        self.addCleanup(lambda: sys.modules.__setitem__("cartogen_ai.core.logger", real) if real else sys.modules.pop("cartogen_ai.core.logger", None))

    def _fake_logger(self, lines):
        module = types.ModuleType("cartogen_ai.core.logger")
        module._RECENT = list(lines)
        module.recent_lines = lambda since=None: [x for x in module._RECENT if since is None or x[0] >= since]
        sys.modules["cartogen_ai.core.logger"] = module
        return module

    def test_lines_logged_during_an_unload_survive_the_reload(self):
        old = self._fake_logger([(100.0, "INFO", "Agent", "started")])
        self.ce.keep_plugin_buffer()
        old._RECENT.append((101.0, "INFO", "CartogenAi", "background_shutdown status=clean"))      # logged while the plugin unloads
        self._fake_logger([(102.0, "INFO", "Agent", "loaded again")])                                # the reload builds a new, empty buffer
        text = "\n".join(self.ce._plugin_lines(since=None))
        self.assertIn("background_shutdown", text)
        self.assertIn("loaded again", text)
        self.assertEqual(text.count("started"), 1)


class TestKitEvidenceFolder(unittest.TestCase):
    def test_the_full_row_id_is_the_rows_own_folder(self):
        import collect_evidence as ce
        root = tempfile.mkdtemp()
        (Path(root) / "evidence" / "C48-ai-integrity").mkdir(parents=True)
        saved = ce._STATE["out"]
        ce._STATE["out"] = root
        try:
            rel = Path(ce._row_folder("C48-ai-integrity")).relative_to(root).as_posix()
        finally:
            ce._STATE["out"] = saved
        self.assertEqual(rel, "evidence/C48-ai-integrity")


class TestKitCards(unittest.TestCase):
    def setUp(self):
        self.rows = {r["id"].split("-")[0]: r for r in json.loads((ROOT / "docs" / "COMPUTER_USE_AGENT_PARTS.json").read_text(encoding="utf-8"))["rows"]}

    def test_c47a_uses_the_filtered_copy_the_script_makes(self):
        import row_setup
        copies = row_setup.spec_for("C47A-output-accuracy-agent")["copies"] if hasattr(row_setup, "spec_for") else \
            row_setup.SETUP["C47A-output-accuracy-agent"]["copies"]
        self.assertTrue(any(c.get("subset") and c["name"] == "districts_filtered" for c in copies))
        self.assertIn("districts_filtered", self.rows["C47A"]["do"])
        self.assertNotIn("Filter...", self.rows["C47A"]["do"])

    def test_c51a_asks_for_values_so_a_tool_runs(self):
        self.assertNotIn("List the fields", self.rows["C51A"]["do"])
        self.assertIn("attribute values", self.rows["C51A"]["do"])

    def test_c46a_replaces_another_file_not_its_own(self):
        self.assertIn("C46A_b.qgz", self.rows["C46A"]["do"])


if __name__ == "__main__":
    unittest.main()
