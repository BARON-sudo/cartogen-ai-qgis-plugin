"""tools/stall_check.py (the supervisor's decision about an open row, offline, no QGIS). Pins the Haiku L1-L6 run's mistake of 2026-12-20: a row was skipped after 40 minutes while the
plugin was still answering its fifth prompt, and the SKIP hid that the prompts had run."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import run_pause as rp
import smoke_cards as sc
import stall_check as st

START = 1_000_000.0


class TestStallCheck(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.results = os.path.join(self.tmp.name, "results")
        os.makedirs(os.path.join(self.results, "outputs", "L1-x"))
        Path(self.results, "ACTIVE_ROW.json").write_text(json.dumps({"row": "L1-x", "started": START, "project": "p.qgz"}), encoding="utf-8")

    def touch(self, rel, when):
        path = Path(self.results, "outputs", "L1-x", rel)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("x", encoding="utf-8")
        os.utime(path, (when, when))

    def test_an_active_row_is_left_alone_however_long_it_runs_under_the_row_limit(self):
        self.touch("cartogen_evidence/t1/steps.jsonl", START + 38 * 60)
        self.assertIsNone(st.decide(self.results, START + 40 * 60, stall_s=20 * 60, row_max_s=50 * 60))      # the old timer skipped exactly here

    def test_an_idle_row_that_sent_requests_is_partial_not_skipped(self):
        self.touch("cartogen_evidence/t1/steps.jsonl", START + 5 * 60)
        self.touch("cartogen_evidence/t2/steps.jsonl", START + 9 * 60)
        got = st.decide(self.results, START + 31 * 60, stall_s=20 * 60, row_max_s=50 * 60)
        self.assertEqual((got["action"], got["row"], got["status"], got["reason"], got["requests"]), ("line", "L1-x", "PARTIAL", "stalled", 2))
        self.assertIn("2 chat request(s)", got["note"])
        self.assertIn("not the tester", got["note"])

    def test_an_idle_row_that_never_reached_the_plugin_pauses_the_run_instead_of_being_skipped(self):
        # PLAN-108, rc22 re-check run 2026-12-20: L2, L3 and L4 were written SKIP after 20 idle minutes while the tester waited for the owner, and a SKIP counts as a result,
        # so a rerun would never have offered them again. Now no line is written and the row stays open.
        got = st.decide(self.results, START + 31 * 60, stall_s=30 * 60, row_max_s=50 * 60)
        self.assertEqual((got["action"], got["row"]), ("pause", "L1-x"))
        self.assertIn("not skipped", got["reason"])

    def test_the_row_limit_applies_even_to_a_busy_row(self):
        self.touch("cartogen_evidence/t1/steps.jsonl", START + 49 * 60)
        got = st.decide(self.results, START + 51 * 60, stall_s=20 * 60, row_max_s=50 * 60)
        self.assertEqual((got["status"], got["reason"]), ("PARTIAL", "row_time_limit"))

    def test_a_limit_of_zero_is_off(self):
        self.assertIsNone(st.decide(self.results, START + 10_000 * 60, stall_s=0, row_max_s=0))

    def test_a_row_with_a_result_or_no_open_row_needs_nothing(self):
        sc.append_result(self.results, {"row": "L1-x", "status": "PASS", "note": "n", "started": 1, "finished": 2, "seconds": 1, "evidence_error": ""})
        self.assertIsNone(st.decide(self.results, START + 10_000 * 60, stall_s=60, row_max_s=60))
        os.remove(os.path.join(self.results, "ACTIVE_ROW.json"))
        self.assertIsNone(st.decide(self.results, START + 10_000 * 60, stall_s=60, row_max_s=60))

    def test_main_writes_one_line_once(self):
        self.touch("cartogen_evidence/t1/steps.jsonl", START + 60)
        args = [self.results, "--stall-minutes", "20", "--row-max-minutes", "50"]
        self.assertEqual(st.main(args, clock=lambda: START + 30 * 60), 0)
        got = sc.load_results(self.results)["L1-x"]
        self.assertEqual((got["status"], got["evidence_error"]), ("PARTIAL", "stalled"))
        before = Path(self.results, "RESULTS_GUI.csv").read_text(encoding="utf-8")
        self.assertEqual(st.main(args, clock=lambda: START + 90 * 60), 0)
        self.assertEqual(Path(self.results, "RESULTS_GUI.csv").read_text(encoding="utf-8"), before)           # idempotent

    def test_a_pause_the_tester_wrote_is_never_cut_short_and_its_time_does_not_count_against_the_row(self):
        rp.pause(self.results, "L1-x", "tester", "model connection: You've hit your usage limit", START + 10 * 60)
        self.assertIsNone(st.decide(self.results, START + 200 * 60, stall_s=30 * 60, row_max_s=50 * 60, give_up_s=40 * 60))
        rp.resume(self.results, START + 190 * 60, "Claude CLI connected")
        self.assertTrue(Path(self.results, "outputs", "L1-x", "RESUMED.txt").exists())              # the stall timer counts from the resume
        self.assertIsNone(st.decide(self.results, START + 200 * 60, stall_s=30 * 60, row_max_s=50 * 60))   # 200 minutes open, 180 of them paused: 20 working minutes
        got = st.decide(self.results, START + 231 * 60, stall_s=0, row_max_s=50 * 60)
        self.assertEqual((got["action"], got["reason"]), ("line", "row_time_limit"))

    def test_a_pause_the_supervisor_made_ends_when_the_row_moves_and_gives_up_only_after_its_limit(self):
        rp.pause(self.results, "L1-x", "supervisor", "nothing changed", START + 30 * 60)
        self.assertIsNone(st.decide(self.results, START + 50 * 60, stall_s=30 * 60, row_max_s=50 * 60, give_up_s=40 * 60))
        self.assertEqual(st.decide(self.results, START + 71 * 60, stall_s=30 * 60, row_max_s=50 * 60, give_up_s=40 * 60)["action"], "give_up")
        self.assertIsNone(st.decide(self.results, START + 999 * 60, stall_s=30 * 60, row_max_s=50 * 60, give_up_s=0))       # 0 = never give up
        self.touch("cartogen_evidence/t1/steps.jsonl", START + 60 * 60)                                  # the tester sent a prompt again
        self.assertEqual(st.decide(self.results, START + 61 * 60, stall_s=30 * 60, row_max_s=50 * 60, give_up_s=40 * 60)["action"], "resume")

    def test_main_pauses_resumes_and_gives_up_without_ever_writing_a_skip(self):
        args = [self.results, "--stall-minutes", "30", "--row-max-minutes", "50", "--give-up-minutes", "40"]
        st.main(args, clock=lambda: START + 31 * 60)
        self.assertEqual(rp.current(self.results)["by"], "supervisor")
        self.touch("cartogen_evidence/t1/steps.jsonl", START + 35 * 60)
        st.main(args, clock=lambda: START + 36 * 60)
        self.assertIsNone(rp.current(self.results))
        self.assertIn("L1-x", Path(self.results, "PAUSES.csv").read_text(encoding="utf-8"))
        import shutil
        shutil.rmtree(Path(self.results, "outputs", "L1-x"))                                               # a new attempt at the row, with no request yet
        os.makedirs(Path(self.results, "outputs", "L1-x"))
        Path(self.results, "ACTIVE_ROW.json").write_text(json.dumps({"row": "L1-x", "started": START + 100 * 60}), encoding="utf-8")
        st.main(args, clock=lambda: START + 131 * 60)
        st.main(args, clock=lambda: START + 172 * 60)
        self.assertTrue(Path(self.results, "TESTER_GONE.txt").exists())
        self.assertIn("No row was skipped", Path(self.results, "TESTER_GONE.txt").read_text(encoding="utf-8"))
        self.assertFalse(Path(self.results, "RESULTS_GUI.csv").exists())                                  # no line at all, so the next run starts at L1


if __name__ == "__main__":
    unittest.main()
