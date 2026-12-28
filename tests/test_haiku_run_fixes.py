"""Fixes from the 1.20.1 Haiku computer-use run of 2026-12-28 (PLAN-131), the parts that run without QGIS: a question about the past names no
output, a map with a page size or an image format is a layout, rule 45 builds a clearly asked map, the result card says where a layer is kept, the
learned provider reads as history, and the test kit keeps the plugin's log across an unload, files evidence in the row's own folder and sets the
C47A filter itself."""
import json
import os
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


class TestOneRunPerPackage(unittest.TestCase):
    """Haiku run of 2026-12-28 on the PC: RUN_EVERYTHING was started twice, two QGIS windows each ran a watcher and a row driver on the same package."""

    def test_a_second_watcher_cannot_take_the_lock(self):
        import subprocess
        import textwrap
        results = tempfile.mkdtemp()
        code = textwrap.dedent(f"""
            import sys, types
            sys.modules['qgis'] = types.ModuleType('qgis'); sys.modules['qgis.PyQt'] = types.ModuleType('qgis.PyQt')
            core = types.ModuleType('qgis.PyQt.QtCore'); core.QTimer = object; sys.modules['qgis.PyQt.QtCore'] = core
            sys.path.insert(0, {str(ROOT / "tools")!r})
            import smoke_watch
            print('held' if smoke_watch.hold_watcher_lock({results!r}) else 'refused')
        """)
        first = subprocess.Popen([sys.executable, "-c", code + "\nimport time; time.sleep(3)"], stdout=subprocess.PIPE, text=True)
        import time
        time.sleep(1.0)
        second = subprocess.run([sys.executable, "-c", code], check=False, capture_output=True, text=True, timeout=30)
        out_first = first.communicate(timeout=30)[0]
        self.assertIn("held", out_first)
        self.assertIn("refused", second.stdout, second.stderr)
        third = subprocess.run([sys.executable, "-c", code], check=False, capture_output=True, text=True, timeout=30)
        self.assertIn("held", third.stdout, "the lock goes with the process that held it")

    def test_the_supervisor_holds_a_run_lock_and_a_second_start_says_so(self):
        ps1 = (ROOT / "tools" / "supervisor.ps1").read_text(encoding="utf-8")
        self.assertIn("[System.IO.FileShare]::None", ps1)
        self.assertIn("ANOTHER RUN_EVERYTHING IS ALREADY RUNNING", ps1)
        import build_computer_use as b
        self.assertIn("if errorlevel 4 if not errorlevel 5", b.EVERYTHING)
        self.assertIn("RUN_EVERYTHING.bat ONCE", b.PROMPT)


class TestRowFilesAreFreshEvenWhenTheOldFolderStays(unittest.TestCase):
    def test_the_copy_goes_over_a_folder_that_could_not_be_removed(self):
        import shutil
        import row_setup
        package, root = tempfile.mkdtemp(), tempfile.mkdtemp()
        os.makedirs(os.path.join(package, "3_test_files"))
        Path(package, "3_test_files", "smoke_data.gpkg").write_text("new", encoding="utf-8")
        old = Path(root, "C46A")
        old.mkdir()
        (old / "smoke_data.gpkg").write_text("old", encoding="utf-8")
        real = shutil.rmtree
        shutil.rmtree = lambda *a, **k: None          # Windows: a file in the folder is still open, so nothing is removed
        try:
            target = row_setup.fresh_files(package, root, "C46A-data-persistence-agent")
        finally:
            shutil.rmtree = real
        self.assertEqual(Path(target, "smoke_data.gpkg").read_text(encoding="utf-8"), "new")


class TestPauseFileRetries(unittest.TestCase):
    def test_a_replace_refused_once_is_tried_again(self):
        import run_pause
        results = tempfile.mkdtemp()
        real, calls = os.replace, []

        def flaky(src, dst):
            calls.append(1)
            if len(calls) == 1:
                raise PermissionError(13, "Permission denied")
            real(src, dst)
        run_pause.os.replace = flaky
        try:
            data = run_pause.pause(results, "C56A-windows-restyle-agent", "tester", "waiting", 100.0)
        finally:
            run_pause.os.replace = real
        self.assertEqual(data["row"], "C56A-windows-restyle-agent")
        self.assertEqual(run_pause.current(results)["row"], "C56A-windows-restyle-agent")


if __name__ == "__main__":
    unittest.main()
