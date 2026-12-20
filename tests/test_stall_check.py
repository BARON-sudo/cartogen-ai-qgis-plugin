"""tools/stall_check.py (the supervisor's decision about an open row, offline, no QGIS). Pins the Haiku L1-L6 run's mistake of 2026-12-20: a row was skipped after 40 minutes while the
plugin was still answering its fifth prompt, and the SKIP hid that the prompts had run."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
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
        self.assertEqual((got["row"], got["status"], got["reason"], got["requests"]), ("L1-x", "PARTIAL", "stalled", 2))
        self.assertIn("2 chat request(s)", got["note"])
        self.assertIn("not the tester", got["note"])

    def test_an_idle_row_that_never_reached_the_plugin_is_a_skip(self):
        got = st.decide(self.results, START + 21 * 60, stall_s=20 * 60, row_max_s=50 * 60)
        self.assertEqual((got["status"], got["reason"], got["requests"]), ("SKIP", "stalled", 0))
        self.assertIn("no chat request reached the plugin", got["note"])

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


if __name__ == "__main__":
    unittest.main()
