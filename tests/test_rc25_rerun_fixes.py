"""Findings of the rc25 four-row rerun (L1, L5, L6, C30; 2026-12-23) fixed at their cause (PLAN-114). Texts and figures are the run's own (read
on the owner's PC by a read-only session). Offline.

Plugin: 1. L6 the default dashboard name was built from a 150-character title, the path reached 286 characters and Windows refused it;
2. L6 the folder the user then gave (a drive path) read as a stray fragment, because of its colon and because the plugin's own error note
hid the question it answered. Kit: 3. the C30 address check failed the step 5 link the card asks for; 4. request_costs listed every request
twice; 5. L1 was put under 'contaminated' for a loop inside the row; 6. the C30 card asked for admin 1 where the plugin defaults to admin 2."""
import datetime
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from cartogen_ai.core.agent import agent_orchestrator as agent_mod
from cartogen_ai.core.agent import task_matcher as tm
from cartogen_ai.core.agent.tools import _paths
from cartogen_ai.core.agent.tools import export_tools as et

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "tools"))
import analyze_smoke_run as asr  # noqa: E402
import reply_checks as rc  # noqa: E402
import request_costs as costs  # noqa: E402

RC25_FOLDER = r"C:/RCTest/cartogen_ai_rc25_four_rows_1.20.0/cartogen_ai_computer_use_1.20.0/results/outputs/L6-middle-east-hazard-watch\data\20_processed"
RC25_TITLE = ("Middle East Hazard Dashboard | 34-60 E, 12-42 N | Retrieved 23 December 2026 | USGS M4.5+ past 30 days and current GDACS alerts")


class TestDashboardDefaultPath(unittest.TestCase):
    def test_the_rc25_title_in_the_rc25_folder_stays_under_the_windows_limit(self):
        with patch.object(et, "_default_export_dir", return_value=RC25_FOLDER), patch.object(et.os.path, "exists", return_value=False):
            path = et._dashboard_output_path(RC25_TITLE, now=datetime.datetime(2026, 12, 23, 23, 26, 9))
        self.assertLess(len(path), 260)
        self.assertLessEqual(len(path), _paths.MAX_DEFAULT_PATH)
        name = os.path.basename(path.replace("\\", "/"))
        self.assertTrue(name.startswith("Middle East Hazard Dashboard"), name)
        self.assertTrue(name.endswith("_20261223_232609.html"), name)

    def test_a_short_title_keeps_its_whole_name(self):
        path = et._dashboard_output_path("Health Access: Sanaa", now=datetime.datetime(2026, 9, 30, 12, 1, 2))
        self.assertEqual(os.path.basename(path), "Health Access_ Sanaa_20260930_120102.html")

    def test_the_stem_is_cut_on_a_word_and_never_below_the_minimum(self):
        self.assertEqual(_paths.fit_file_stem("/x", "alpha beta gamma delta epsilon", max_stem=20), "alpha beta gamma")
        deep = "/" + "d" * 300
        self.assertEqual(len(_paths.fit_file_stem(deep, "a long readable title here", min_stem=8)), 8)
        self.assertEqual(_paths.fit_file_stem("/x", "short"), "short")

    def test_a_failed_write_says_why_instead_of_a_bare_errno(self):
        long_path = "C:/" + "x" * 280 + ".html"
        self.assertIn("260", et._path_failure_hint(FileNotFoundError(2, "No such file or directory"), long_path))
        missing = os.path.join(tempfile.gettempdir(), "cartogen_no_such_folder_rc25", "d.html")
        self.assertIn("does not exist", et._path_failure_hint(FileNotFoundError(2, "No such file or directory"), missing))
        self.assertEqual(et._path_failure_hint(ValueError("x"), missing), "")


class TestFolderAnswerIsNotAFragment(unittest.TestCase):
    def test_drive_and_unc_paths_are_answers(self):
        for answer in (r"C:\rc21test\L6", "C:/rc21test/L6", r"\\server\share\maps", "~/maps", "./out", '"D:\\maps"'):
            self.assertFalse(tm.is_stray_fragment(answer), answer)

    def test_the_known_fragment_is_still_caught(self):
        self.assertTrue(tm.is_stray_fragment("template: access_map"))

    def _agent(self, last_reply):
        agent = agent_mod.CartogenAi.__new__(agent_mod.CartogenAi)
        agent.task_manager = MagicMock()
        agent.task_manager.tasks = []
        agent._read_history_snapshot = lambda: [{"role": "assistant", "content": last_reply}]
        return agent

    def test_the_question_counts_even_when_the_error_note_follows_it(self):
        """rc25 L6: the reply asked where to save, then the plugin added a 400-character note about the failed write."""
        reply = "I could not save the dashboard. Which folder should I save it in?"
        note = f"\n\n{agent_mod.TOOL_ERROR_NOTE_MARK} a tool call in this turn (`generate_html_dashboard`) actually returned an error that isn't reflected above: " + "x" * 450
        self.assertFalse(self._agent(reply + note)._is_stray_fragment_turn("folder: maps"))
        self.assertTrue(self._agent("Saved." + note)._is_stray_fragment_turn("folder: maps"))


class TestKitFixes(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="cartogen_rc25_"))
        self.addCleanup(shutil.rmtree, self.root, True)

    def add(self, row, stamp, request, reply, steps=(), branch="outputs"):
        folder = self.root / branch / row / "cartogen_evidence" / stamp
        folder.mkdir(parents=True)
        (folder / "summary.md").write_text(f"## Request\n\n{request}\n\n## Steps\n\n## Final reply\n\n{reply}\n\n## Usage\n", encoding="utf-8")
        (folder / "steps.jsonl").write_text("\n".join(json.dumps(s) for s in steps), encoding="utf-8")

    def test_c30_step_5_may_give_the_link_the_plugin_listed(self):
        link = "https://unosat.org/static/unosat_filesystem/yem_damage.zip"
        load = {"tool": "load_hdx_resource", "result": json.dumps({"success": True, "layer_name": "yem_admin2", "licence_recorded_on_layer": True, "resource": {"hdx_hosted": True}})}
        self.add("C30-hdx-resource", "20261223-000001_t1", "Now load the Yemen subnational administrative boundaries file from HDX.", "Loaded.", [load])
        elsewhere = {"tool": "load_hdx_resource", "result": json.dumps({"success": True, "nothing_loaded": True, "hosted_elsewhere": [{"name": "damage", "link": link}]})}
        self.add("C30-hdx-resource", "20261223-000002_t2", "Search HDX for a Yemen dataset that has a file not hosted by HDX (a link to another website), and load that file.",
                 f"Nothing was loaded. The file is here: {link}", [elsewhere])
        requests = rc.load_requests(str(self.root), "C30-hdx-resource")
        self.assertEqual(rc.check_hdx_licence_kept(requests)[0], rc.PASS)

    def test_c30_still_fails_an_address_the_plugin_never_listed(self):
        load = {"tool": "load_hdx_resource", "result": json.dumps({"success": True, "layer_name": "yem_admin2", "licence_recorded_on_layer": True, "resource": {"hdx_hosted": True}})}
        self.add("C30-hdx-resource", "20261223-000001_t1", "Now load the Yemen boundaries file.",
                 "Downloaded from https://data.humdata.org/dataset/cod-ab-yem/resource/abc/download/yem.zip", [load])
        self.assertEqual(rc.check_hdx_licence_kept(rc.load_requests(str(self.root), "C30-hdx-resource"))[0], rc.FAIL)

    def test_a_request_copied_to_outputs_and_evidence_is_counted_once(self):
        steps = [{"tool": "get_layers", "result": "{}"}]
        for branch in ("outputs", "evidence"):
            self.add("L1-yemen-health-access", "20261223-223644_t7", "Map health facility density.", "Done.", steps, branch=branch)
        self.add("L1-yemen-health-access", "20261223-223841_t8", "Add food insecurity.", "Done.", steps)
        rows = costs.read_requests(str(self.root))
        self.assertEqual([r["stamp"] for r in rows], ["20261223-223644_t7", "20261223-223841_t8"])

    def test_a_loop_inside_the_row_is_not_contamination(self):
        note = "all six steps ran with layers on the map, but step 3 looped and added duplicate density layers"
        causes = asr.likely_causes("PARTIAL", note)
        self.assertNotIn("contaminated", causes)
        self.assertIn("model loop", causes)
        e3 = "Setup note: duplicate smoke_admin layers were added by repeated Add clicks. The MAIN frame shows the WHOLE DEM edge to edge."
        self.assertIn("contaminated", asr.likely_causes("FAIL", e3))

    def test_the_c30_card_accepts_the_admin_level_the_plugin_defaults_to(self):
        rows = json.loads((REPO / "docs" / "FULL_SMOKE_ROWS.json").read_text(encoding="utf-8"))
        rows = rows if isinstance(rows, list) else rows.get("rows", [])
        c30 = next(r for r in rows if r["id"].startswith("C30"))
        self.assertIn("admin 1 or admin 2", c30["expect"])
        self.assertIn("says which level", c30["expect"])
        self.assertIn("allowed in step 5", c30["pass_if"])


if __name__ == "__main__":
    unittest.main()
