"""Alaa, 2026-12-16: a row that checks a TOOL counts as verified by the real-QGIS tests CI runs; a row about the model's choices or how a page looks does not.
These tests pin the rule (offline, pure): which rows, what proof, and what the report does with them."""
import json
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import analyze_smoke_run as asr  # noqa: E402
import build_full_smoke as full  # noqa: E402
import smoke_cards as sc  # noqa: E402

# Rows that are about the model's choice (routing, wording), about how a page or panel looks, or that compare with another program or a service: never counted from CI.
NOT_FROM_CI = ("A1-layout-script", "A2-settings-connections", "B1-routing-plain", "B2-routing-places-data", "B3-language", "B4-long-request", "B5-chat-formatting", "B6-mesh-to-raster",
               "V3-contour", "V4-animate", "V5-profile", "V6-charts", "V7-merge", "V8-raster", "C8-table-and-map-display", "C9-renderers", "C19-persona-request", "C20-environment-looks",
               "C21-spatial-autocorrelation", "C22-hotspots-gi-star", "C23-cluster-scan", "C24-health-rates", "C25-public-health-look", "C26-r2-routing", "E3-layout-model",
               "E5-raster-styling", "R1-H1-persona-panel", "W7-mcp-dialog", "V2-stop", "F4-new-chat", "D1-fetch-live", "C31-hapi", "C32-us-hydrology")


def _rows():
    return full.all_rows(full.load())


class TestWhichRowsCount(unittest.TestCase):
    def test_every_listed_row_is_backed_by_a_real_qgis_test_and_needs_no_internet(self):
        self.assertEqual(full.ci_problems(_rows(), full.load()), [])

    def test_the_rows_about_the_model_or_a_look_or_another_program_are_not_listed(self):
        listed = set(full.load()["ci_tool_rows"])
        self.assertEqual(sorted(listed & set(NOT_FROM_CI)), [])

    def test_a_row_with_a_covered_entry_that_has_no_live_test_cannot_be_listed(self):
        doc = dict(full.load(), ci_tool_rows={"B1-routing-plain": "x"})
        row = next(r for r in _rows() if r["id"] == "B1-routing-plain")
        features = json.loads(full.LEDGER.read_text(encoding="utf-8"))["features"]
        self.assertEqual(full.ci_live_tests_for(row, doc, features), [])

    def test_each_card_names_test_files_that_exist(self):
        cards = [c for c in sc.make_cards(_rows()) if c["ci_live_tests"]]
        self.assertGreaterEqual(len(cards), 20)
        for card in cards:
            for name in card["ci_live_tests"]:
                self.assertTrue(os.path.isfile(os.path.join(ROOT, name)), f"{card['id']}: {name}")

    def test_ledger_entries_counted_are_only_those_every_covering_row_of_which_is_a_tool_row(self):
        rows = _rows()
        ids = set(full.ledger_ci_verified(rows))
        by_other = {i for r in rows if not r.get("ci_live_tests") for i in r["covers"]}
        self.assertFalse(ids & by_other)
        self.assertGreater(len(ids), 20)


def _card(**kw):
    base = {"id": "X", "can_run": True, "model_needed": False, "ci_live_tests": ["tests/test_x_live.py"]}
    base.update(kw)
    return base


EVIDENCE = {"window": False, "layers": False, "plugin_evidence": False, "tools": [], "notes": False}


class TestTheReport(unittest.TestCase):
    def test_a_tool_row_nobody_ran_is_ci_verified(self):
        trust, why = asr.judge(_card(), None, dict(EVIDENCE))
        self.assertEqual(trust, "CI-VERIFIED")
        self.assertIn("tests/test_x_live.py", why)

    def test_a_human_only_tool_row_is_ci_verified_too(self):
        self.assertEqual(asr.judge(_card(can_run=False, why_not="a person"), None, dict(EVIDENCE))[0], "CI-VERIFIED")

    def test_a_row_without_ci_tests_stays_no_result_or_human(self):
        self.assertEqual(asr.judge(_card(ci_live_tests=[]), None, dict(EVIDENCE))[0], "NO RESULT")
        self.assertEqual(asr.judge(_card(ci_live_tests=[], can_run=False, why_not="a person"), None, dict(EVIDENCE))[0], "HUMAN ROW")

    def test_a_failure_someone_saw_outranks_ci(self):
        for status in ("FAIL", "PARTIAL", "SKIP"):
            self.assertEqual(asr.judge(_card(), {"status": status, "note": "n"}, dict(EVIDENCE))[0], "CLAIMED", status)

    def test_a_pass_without_evidence_is_ci_verified_not_unsupported_and_says_so(self):
        trust, why = asr.judge(_card(), {"status": "PASS"}, dict(EVIDENCE), dock_shown=True)
        self.assertEqual(trust, "CI-VERIFIED")
        self.assertIn("no evidence", why)
        trust, _ = asr.judge(_card(), {"status": "PASS"}, dict(EVIDENCE), dock_shown=False)
        self.assertEqual(trust, "CI-VERIFIED")

    def test_a_pass_with_evidence_is_still_verified_by_the_screen_evidence(self):
        ev = dict(EVIDENCE, window=True, layers=True)
        self.assertEqual(asr.judge(_card(), {"status": "PASS"}, ev)[0], "VERIFIED")

    def test_a_model_row_without_ci_tests_keeps_every_old_outcome(self):
        card = _card(ci_live_tests=[], model_needed=True)
        self.assertEqual(asr.judge(card, {"status": "PASS"}, dict(EVIDENCE))[0], "UNSUPPORTED")
        self.assertEqual(asr.judge(card, None, dict(EVIDENCE))[0], "NO RESULT")


if __name__ == "__main__":
    unittest.main()
