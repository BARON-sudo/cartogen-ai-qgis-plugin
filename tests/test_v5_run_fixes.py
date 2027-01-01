"""Fixes from the v5 Haiku run of 2027-01-02 (PLAN-131): a page map needs a print layout, a note's reply says it is kept at the next save, the kit slows the Stop rows
and resizes the Cartogen window from a file, and a results file written again is not a list of problems. Offline."""
import json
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


class TestTheC46ACardRemembersBeforeItSaves(unittest.TestCase):
    """C46A: the note of step 4 was stored after the save of step 3, so closing rightly asked to save. The card now stores the note first."""

    def test_order(self):
        card = next(r for r in json.loads((ROOT / "docs" / "COMPUTER_USE_AGENT_PARTS.json").read_text(encoding="utf-8"))["rows"] if r["id"].startswith("C46A"))
        self.assertLess(card["do"].index("Remember that the survey team"), card["do"].index("Save the project as"))
        self.assertIn("(4) the save reply", card["expect"])

    def test_the_note_says_it_is_kept_at_the_next_save(self):
        text = (ROOT / "src" / "cartogen_ai" / "core" / "agent" / "memory.py").read_text(encoding="utf-8")
        self.assertIn("goes into the project file at the next save", text)


class TestSlowStepsForTheStopRows(unittest.TestCase):
    def test_only_the_stop_rows_are_slow_and_the_card_says_so(self):
        import row_setup
        slow = sorted(r for r, spec in row_setup.SETUP.items() if spec.get("slow_tools"))
        self.assertEqual(slow, ["C48-ai-integrity", "C52A-dock-header-composer-agent", "C53A-dock-cards-context-agent"])
        self.assertTrue(any("seconds before it runs" in line for line in row_setup.describe("C53A-dock-cards-context-agent", "F")))
        self.assertFalse(any("seconds before it runs" in line for line in row_setup.describe("C54A-result-cards-agent", "F")))
        self.assertIn('set_tool_pause(spec.get("slow_tools", 0))', Path(row_setup.__file__).read_text(encoding="utf-8"))

    def test_the_pause_waits_then_runs_or_reports_the_stop(self):
        import types
        import kit_requests
        calls = []

        class Agent:
            def _execute_tool(self, name, arguments):
                calls.append(name)
                return {"success": True}
        agent_mod = types.ModuleType("fake.core.agent.agent_orchestrator")
        agent_mod.CartogenAi = Agent
        Agent.__module__ = agent_mod.__name__
        stop = {"on": False}
        signal = types.ModuleType("fake.core.cancel_signal")
        signal.is_cancelled = lambda: stop["on"]
        sys.modules[agent_mod.__name__], sys.modules[signal.__name__] = agent_mod, signal
        self.addCleanup(sys.modules.pop, agent_mod.__name__, None)
        self.addCleanup(sys.modules.pop, signal.__name__, None)
        self.addCleanup(kit_requests.set_tool_pause, 0, Agent)
        self.assertIn("waits 0.3 s", kit_requests.set_tool_pause(0.3, Agent))
        self.assertEqual(Agent()._execute_tool("buffer", "{}"), {"success": True})
        stop["on"] = True
        self.assertEqual(Agent()._execute_tool("style", "{}"), {"success": False, "error": kit_requests.STOPPED})
        self.assertEqual(calls, ["buffer"])
        self.assertEqual(kit_requests.set_tool_pause(0, Agent), "steps run at normal speed")
        self.assertEqual(Agent()._execute_tool("style", "{}"), {"success": True})


class TestTheWindowWidthByFile(unittest.TestCase):
    def test_the_word_is_applied_once_and_answered(self):
        import kit_requests
        root = tempfile.mkdtemp(prefix="cartogen_window_")
        asked = []
        Path(root, kit_requests.WINDOW_REQUEST).write_text("narrow\n", encoding="utf-8")
        self.assertEqual(kit_requests.window_request(root, apply=lambda m: asked.append(m) or "Settings is 520 px wide"), "Settings is 520 px wide")
        self.assertFalse(Path(root, kit_requests.WINDOW_REQUEST).exists())
        self.assertIn("520 px", Path(root, kit_requests.WINDOW_DONE).read_text(encoding="utf-8"))
        self.assertEqual(kit_requests.window_request(root, apply=lambda m: asked.append(m) or "x"), "")
        self.assertEqual(asked, ["narrow"])

    def test_the_card_and_the_kit_use_the_file(self):
        card = next(r for r in json.loads((ROOT / "docs" / "COMPUTER_USE_AGENT_PARTS.json").read_text(encoding="utf-8"))["rows"] if r["id"].startswith("C56A"))
        self.assertIn("WINDOW.txt", card["do"])
        self.assertNotIn("Drag the Settings window", card["do"])
        self.assertIn("kit_requests.window_request(self.root)", (ROOT / "tools" / "row_driver.py").read_text(encoding="utf-8"))
        import build_computer_use
        self.assertIn("kit_requests.py", build_computer_use.TOOLS)
        self.assertIn("WINDOW.txt", build_computer_use.PROMPT)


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
