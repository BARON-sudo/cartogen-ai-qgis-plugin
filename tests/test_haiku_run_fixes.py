"""Fixes from the 1.20.1 Haiku computer-use run of 2026-12-28 (PLAN-131), the parts that run without QGIS: a question about the past names no
output, a map with a page size or an image format is a layout, rule 45 builds a clearly asked map, the result card says where a layer is kept, the
learned provider reads as history, and the test kit keeps the plugin's log across an unload, files evidence in the row's own folder and sets the
C47A filter itself."""
import json
import os
import sys
import tempfile
import types
import typing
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


# ---- Second Haiku run of 2026-12-28 (0 PASS, 9 PARTIAL, 4 FAIL): the parts that run without QGIS ------------------------------------------------------------

class TestANamedOutputGetsItsFollowUp(unittest.TestCase):
    """C45A and C47A: 'Make an A3 landscape map ... and export it as PDF' matched no task, so it had no contract and the turn ended on the model's plan."""

    def test_a_map_request_with_no_task_gets_a_layout_contract(self):
        from cartogen_ai.core.services.prompt_refiner import analyze_request
        analysis = analyze_request("Make an A3 landscape map of the districts with the sources OpenStreetMap, OCHA via HDX and WorldPop, and export it as PDF.")
        self.assertIsNotNone(analysis["contract"])
        self.assertEqual(analysis["contract"]["kind"], "layout")
        # v5 Haiku run, 2027-01-02 (C47A): print_map's picture of the map view met this contract with a PNG and no layout. A page needs create_print_layout.
        self.assertEqual(analysis["contract"]["render"], ["create_print_layout"])
        self.assertEqual(analysis["contract"]["format"], ".pdf")

    def test_a_question_or_a_plain_chat_gets_none(self):
        from cartogen_ai.core.services.prompt_refiner import analyze_request
        for query in ("Did you export my map to PDF yesterday?", "What is a choropleth map?", "Count the features in sites"):
            self.assertIsNone(analyze_request(query)["contract"], query)

    def test_a_named_file_format_alone_gets_no_new_contract(self):
        from cartogen_ai.core.services.prompt_refiner import explicit_contract
        self.assertIsNone(explicit_contract(task_matcher, "Load the GeoJSON at https://example.org/test.geojson and export it to GeoPackage"))
        self.assertEqual(explicit_contract(task_matcher, "Make an A4 map of smoke_points and export it as PNG")["kind"], "layout")

    def test_a_reply_that_asks_back_stops_the_follow_up(self):
        text = (ROOT / "src" / "cartogen_ai" / "core" / "ui" / "chat_tab_widget.py").read_text(encoding="utf-8")
        self.assertIn('str(response or "").rstrip().endswith("?")', text)
        self.assertIn("self._enforce_output_contract(sent_text, response)", text)


class TestWindowsFollowTheThemeFile(unittest.TestCase):
    """C56B: Settings and Memory stayed light in Night Mapping on Windows. The theme's own palette file wins when it is dark and the live palette is light."""

    NIGHT = "0:#aaa\n2:#323232\n3:#ddd\n5:#535353\n6:#ddd\n7:#fff\n9:#202020\n10:#535353\n12:#d7801a\n13:#323232\n16:#535353\n20:#535353\n"
    LIGHT: typing.ClassVar[dict] = {"window": "#efefef", "alt_base": "#f7f7f7", "base": "#ffffff", "text": "#000000", "highlight": "#308cc6", "highlighted_text": "#ffffff",
             "muted_text": "#7f7f7f", "mid": "#b8b8b8"}

    def _tp(self):
        """theme_palette loaded on its own, with a stand-in for the one Qt import it makes at load time; the stand-ins leave sys.modules afterwards."""
        import importlib.util
        names = ("qgis", "qgis.PyQt", "qgis.PyQt.QtWidgets")
        saved = {name: sys.modules.get(name) for name in names}
        if saved["qgis.PyQt.QtWidgets"] is None:
            for name in names:
                if saved[name] is None:
                    sys.modules[name] = types.ModuleType(name)
            sys.modules["qgis.PyQt.QtWidgets"].QApplication = object
        try:
            spec = importlib.util.spec_from_file_location("theme_palette_t", ROOT / "src" / "cartogen_ai" / "core" / "ui" / "theme_palette.py")
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
        finally:
            for name, mod in saved.items():
                if mod is None:
                    sys.modules.pop(name, None)
        return module

    def test_a_dark_theme_file_replaces_a_light_live_palette(self):
        tp = self._tp()
        merged = tp.merge_theme_file(self.LIGHT, tp.parse_palette_file(self.NIGHT))
        self.assertEqual(merged["window"], "#535353")
        self.assertEqual(merged["base"], "#202020")
        self.assertEqual(merged["text"], "#aaa")
        self.assertLess(tp._luminance(merged["window"]), 0.5)

    def test_a_live_palette_that_is_already_dark_or_a_light_file_is_kept(self):
        tp = self._tp()
        dark = dict(self.LIGHT, window="#323232")
        self.assertIs(tp.merge_theme_file(dark, tp.parse_palette_file(self.NIGHT)), dark)
        self.assertIs(tp.merge_theme_file(self.LIGHT, {10: "#f0f0f0"}), self.LIGHT)
        self.assertIs(tp.merge_theme_file(self.LIGHT, {}), self.LIGHT)

    def test_one_palette_source_for_the_panel_and_the_windows(self):
        text = (ROOT / "src" / "cartogen_ai" / "core" / "ui" / "theme.py").read_text(encoding="utf-8")
        self.assertIn("from .theme_palette import extract_theme_palette", text)


class TestAttributeValues(unittest.TestCase):
    """C51A: 'Show the attribute values of the first three features of sites' came back as field names only."""

    def test_values_come_back_as_json_ready_values(self):
        from cartogen_ai.core.agent.tools._attribute_values import attribute_values, plain_value

        class Null:
            def isNull(self):
                return True

        class Feature:
            def __init__(self, values):
                self._values = values

            def attributes(self):
                return self._values

        class Layer:
            def fields(self):
                return types.SimpleNamespace(names=lambda: ["id", "name", "note"])

            def getFeatures(self):
                return iter([Feature([i, f"site {i}", Null()]) for i in range(1, 30)])

            def featureCount(self):
                return 29

        out = attribute_values(Layer(), 3)
        self.assertEqual(out["shown"], 3)
        self.assertEqual(out["features"][0], {"id": 1, "name": "site 1", "note": None})
        self.assertEqual(attribute_values(Layer(), 500)["shown"], 20)
        self.assertEqual(plain_value(2.5), 2.5)
        self.assertEqual(plain_value([1, 2]), "[1, 2]")

    def test_the_confirmed_line_shows_the_values(self):
        from cartogen_ai.core.ui import value_lines
        from cartogen_ai.core.ui.chat_formatting import summarize_tool_result
        line = summarize_tool_result({"fields": ["id", "name"], "features": [{"id": 1, "name": "a"}, {"id": 2, "name": None}], "shown": 2,
                                      "feature_count": 40, "egress_override_note": "Sent once."})
        self.assertEqual(line, "feature count: 40; 2 of 40 features: (1) id=1, name=a | (2) id=2, name=None; Sent once.")
        many = summarize_tool_result({"features": [{"text": "x" * 200}] * 20, "feature_count": 20})
        self.assertLessEqual(len(many), value_lines.LIMIT + 4)


class TestPanelWidthByFile(unittest.TestCase):
    """C50A, C52A, C55A: dragging the panel edge did nothing for the tester and C55A left the panel floating. A card step writes one word into PANEL.txt."""

    def test_the_word_is_applied_once_and_answered(self):
        import row_setup
        root = tempfile.mkdtemp(prefix="cartogen_panel_")
        asked = []
        Path(root, row_setup.PANEL_REQUEST).write_text("narrow\n", encoding="utf-8")
        self.assertEqual(row_setup.panel_request(root, apply=lambda m: asked.append(m) or "docked 330 px wide"), "docked 330 px wide")
        self.assertEqual(asked, ["narrow"])
        self.assertFalse(Path(root, row_setup.PANEL_REQUEST).exists())
        self.assertIn("docked 330 px wide", Path(root, row_setup.PANEL_DONE).read_text(encoding="utf-8"))
        self.assertEqual(row_setup.panel_request(root, apply=lambda m: asked.append(m) or "x"), "")
        Path(root, row_setup.PANEL_REQUEST).write_text("tiny", encoding="utf-8")
        self.assertIn("not narrow, normal or wide", row_setup.panel_request(root, apply=lambda m: asked.append(m) or "x"))
        self.assertEqual(asked, ["narrow"])

    def test_the_cards_use_the_file_not_a_drag(self):
        import row_setup
        parts = (ROOT / "docs" / "COMPUTER_USE_AGENT_PARTS.json").read_text(encoding="utf-8")
        self.assertNotIn("Drag the left edge", parts)
        self.assertNotIn("Drag the floating panel", parts)
        self.assertGreaterEqual(parts.count("PANEL.txt"), 5)
        self.assertIn("panel_request(self.root)", (ROOT / "tools" / "row_driver.py").read_text(encoding="utf-8"))
        text = Path(row_setup.__file__).read_text(encoding="utf-8")
        self.assertIn('set_panel("normal")', text)
        import build_computer_use
        self.assertIn("PANEL.txt (narrow, normal or wide)", build_computer_use.PROMPT)       # the first message says it is a file the tester may write
        self.assertNotIn('plugins.get("cartogen_ai")', text)          # the plugin's key in qgis.utils.plugins is its folder name, cartogen_ai_plugin


# ---- Owner's ask of 2026-12-28: "fix all the problems i need fully automated live smoke test ... with the troubleshooting of the issues during the test" -------

class TestTheRunCleansAndRepairsItself(unittest.TestCase):
    def test_a_new_run_empties_the_work_folder_of_the_kits_own_files_only(self):
        import run_hygiene
        pkg = tempfile.mkdtemp(prefix="cartogen_pkg_")
        root = tempfile.mkdtemp(prefix="cartogen_short_")
        for folder in ("C45A", "C52A", "L5", "C46A_stale_20261228_101010"):
            os.makedirs(os.path.join(root, folder, "deep"))
            Path(root, folder, "deep", "x.gpkg").write_text("old", encoding="utf-8")
        for name in ("CARD.md", "RESULT.txt", "RESULT.txt.done", "PANEL.txt", "PANEL_DONE.txt", "my_notes.txt"):
            Path(root, name).write_text("old", encoding="utf-8")
        os.makedirs(os.path.join(root, "Personal"))
        said = run_hygiene.start(pkg, env={"CARTOGEN_SHORT_ROOT": root})
        self.assertEqual(sorted(os.listdir(root)), ["Personal", "my_notes.txt"])           # what is not the kit's is never touched
        self.assertIn("left alone, not the kit's: Personal, my_notes.txt", said[-1])

    def test_a_run_that_carries_on_keeps_the_work_folder(self):
        import run_hygiene
        pkg = tempfile.mkdtemp(prefix="cartogen_pkg_")
        root = tempfile.mkdtemp(prefix="cartogen_short_")
        os.makedirs(os.path.join(pkg, "results"))
        Path(pkg, "results", "RESULTS_GUI.csv").write_text("row,status\nC45A-x,PASS\n", encoding="utf-8")
        os.makedirs(os.path.join(root, "C46A"))
        said = run_hygiene.start(pkg, env={"CARTOGEN_SHORT_ROOT": root})
        self.assertTrue(os.path.isdir(os.path.join(root, "C46A")))
        self.assertIn("carrying on a run that has 1 result lines", said[0])

    def test_a_fresh_run_moves_the_earlier_results_aside(self):
        import run_hygiene
        pkg = tempfile.mkdtemp(prefix="cartogen_pkg_")
        root = tempfile.mkdtemp(prefix="cartogen_short_")
        os.makedirs(os.path.join(pkg, "results", "evidence", "C45A-x"))
        Path(pkg, "results", "RESULTS_GUI.csv").write_text("row,status\nC45A-x,SKIP\n", encoding="utf-8")
        Path(pkg, "results", "RUN.lock").write_text("", encoding="utf-8")
        os.makedirs(os.path.join(root, "C45A"))
        said = run_hygiene.start(pkg, fresh=True, env={"CARTOGEN_SHORT_ROOT": root})
        self.assertEqual(sorted(os.listdir(os.path.join(pkg, "results"))), ["RUN.lock", "old_runs"])
        old = os.listdir(os.path.join(pkg, "results", "old_runs"))[0]
        self.assertTrue(os.path.isfile(os.path.join(pkg, "results", "old_runs", old, "RESULTS_GUI.csv")))
        self.assertFalse(os.path.exists(os.path.join(root, "C45A")))                       # with the old results gone, this is a new run: the folder is emptied
        self.assertIn("moved to", said[0])

    def test_the_report_lists_every_problem_and_what_the_kit_did(self):
        import run_hygiene
        results = tempfile.mkdtemp(prefix="cartogen_results_")
        Path(results, "supervisor.log").write_text(
            "2026-12-28T21:00:00 starting QGIS, attempt 1, rows left: 13\n"
            "2026-12-28T21:30:00 QGIS exited, code -1073741819\n"
            "2026-12-28T21:30:05 starting QGIS, attempt 2, rows left: 6\n"
            "2026-12-28T21:50:00 WATCHDOG: the watcher wrote nothing for 10 minutes: closing QGIS\n"
            "2026-12-28T22:00:00 QGIS exited, code 0\n", encoding="utf-8")
        Path(results, "watcher.log").write_text("2026-12-28T21:10:00 row driver: C46A-x: SKIP written by the kit after two failed set-ups: disk full\n", encoding="utf-8")
        Path(results, "capture_errors.txt").write_text("PrintWindow failed\n", encoding="utf-8")
        text = run_hygiene.problems_section(results, duplicates=["C49A-x"])
        for need in ("QGIS closed or crashed", "QGIS had to be started again", "QGIS stopped answering", "a row could not be set up", "a picture from outside QGIS failed",
                     "RESULTS_GUI.csv gives a row more than one verdict", "C49A-x"):
            self.assertIn(need, text)
        self.assertNotIn("attempt 1,", text)                                                  # the first start and a clean exit are not problems
        self.assertNotIn("code 0", text)
        self.assertIn("None found", run_hygiene.problems_section(tempfile.mkdtemp()))

    def test_a_row_whose_set_up_fails_twice_is_skipped_by_the_kit_with_the_reason(self):
        import row_driver
        import smoke_cards as sc
        pkg = tempfile.mkdtemp(prefix="cartogen_pkg_")
        results = os.path.join(pkg, "results")
        os.makedirs(results)
        os.environ["CARTOGEN_SHORT_ROOT"] = tempfile.mkdtemp(prefix="cartogen_short_")
        self.addCleanup(os.environ.pop, "CARTOGEN_SHORT_ROOT", None)
        tries, log = [], []

        def apply(card, skip_render):
            tries.append(card["id"])
            return {"card": "CARD", "ok": False, "problems": ["the private file copy could not be made: disk full"], "files": "", "project": ""}
        d = row_driver.RowDriver(pkg, results, [{"id": "C46A-x", "can_run": True}], apply=apply, finish=lambda c, s: None, log=log.append, clock=lambda: 1000.0,
                                 ready=lambda: True, grace_s=0, result_settle_s=0)
        d._open({"id": "C46A-x", "can_run": True}, skip_render=False)
        self.assertEqual(tries, ["C46A-x", "C46A-x"])
        line = sc.load_results(results)["C46A-x"]
        self.assertEqual(line["status"], "SKIP")
        self.assertIn("disk full", line["note"])
        self.assertTrue(any("SKIP written by the kit" in entry for entry in log))

    def test_the_supervisor_cleans_up_rewrites_the_report_and_watches_the_watcher(self):
        sup = (ROOT / "tools" / "supervisor.ps1").read_text(encoding="utf-8")
        self.assertIn("run_hygiene.py", sup)
        self.assertIn("[switch]$Fresh", sup)
        self.assertIn("WATCHDOG", sup)
        self.assertIn("the results changed after the report", sup)


class TestTheInstallScript(unittest.TestCase):
    """tools/install_and_start.ps1 replaces the hand steps (download, check, unzip, first message, start). PowerShell does not run in this sandbox, so these are
    text checks; the script was not run on Windows here."""

    def test_it_checks_unzips_fills_the_first_message_and_starts_a_fresh_run_once(self):
        text = (ROOT / "tools" / "install_and_start.ps1").read_text(encoding="utf-8")
        for need in ("Get-FileHash -Algorithm SHA256", "Unblock-File", "Expand-Archive", "_old_", "BUILD.txt", "Set-Clipboard", "FIRST_MESSAGE_FILLED.txt",
                     '-ArgumentList "-Fresh"', 'Get-Process -Name "qgis-bin"', "Run with PowerShell"):
            self.assertIn(need, text)
        import build_computer_use
        message = build_computer_use.PROMPT
        for placeholder in ("<PASTE THE FULL PATH OF THE NEW, FRESHLY UNZIPPED cartogen_ai_computer_use FOLDER HERE>",
                            "<NAME OF THE MODEL OR CLI CONNECTION ALREADY SET UP IN CARTOGEN AI>"):
            self.assertIn(placeholder, text)
        self.assertIn('-Pkg "%PKG%" %*', build_computer_use.EVERYTHING)                        # RUN_EVERYTHING.bat passes -Fresh on to the supervisor
        self.assertIn("run_hygiene.py", build_computer_use.TOOLS)
        self.assertTrue(message)


class TestSupervisorVariableNames(unittest.TestCase):
    """PC run of package v5, 2027-01-02: `$fresh = @(...)` in the supervisor's start-up check wrote into the new `[switch]$Fresh` parameter (PowerShell names
    ignore case), failed with "Cannot convert System.Object[] to SwitchParameter", and the check then warned that the watcher had not started."""

    def test_no_assignment_reuses_a_parameter_name_in_any_case(self):
        import re
        for name in ("supervisor.ps1", "install_and_start.ps1"):
            text = (ROOT / "tools" / name).read_text(encoding="utf-8")
            block = re.search(r"param\((.*?)\)\s*\n", text, re.S).group(1)
            params = {p.lower() for p in re.findall(r"\$(\w+)", block)}
            assigned = set(re.findall(r"(?m)(?:^|;|\{)\s*\$(\w+)\s*=[^=]", text))
            clash = sorted(a for a in assigned if a.lower() in params and a not in ("Zip",))          # install_and_start fills its own -Zip when none is given
            self.assertEqual(clash, [], name)
