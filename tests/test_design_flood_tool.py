"""calculate_design_flood (PLAN-075 item B): the tool never invents an input, fits a rainfall depth only from a long enough record, returns a source sentence ready for the hydraulic tool, and
says what the method does not cover. The numerical core has its own tests in tests/test_hydrology_design.py. Pure Python."""
import unittest

from cartogen_ai.core.agent.tools.design_flood_tool import calculate_design_flood, refusal_for_inputs
from cartogen_ai.core.agent.tools.registry import TOOL_REGISTRY

BASE = {"area_km2": 40.0, "curve_number": 80, "curve_number_source": "an explicit assumption of this test", "time_of_concentration_h": 2.5, "duration_h": 6.0,
        "rainfall_source": "a stated design depth of this test"}
MAXIMA = [30, 42, 55, 38, 61, 47, 52, 36, 70, 44, 58, 40, 49, 66, 33, 51]


class TestRefusals(unittest.TestCase):
    def test_no_rainfall_source_or_curve_number_source_is_refused_naming_the_field(self):
        for blank in (None, "", "  "):
            self.assertIn("rainfall_source", refusal_for_inputs(blank, "x"))
            self.assertIn("curve_number_source", refusal_for_inputs("x", blank))
        self.assertIsNone(refusal_for_inputs("a", "b"))

    def test_a_source_that_only_points_at_an_earlier_turn_is_refused(self):
        """Smoke run 2026-12-15 row E6 step 15: 'previous turn scenario: user-stated assumption' was accepted as a curve number source."""
        refusal = refusal_for_inputs("gauge record", "previous turn scenario: user-stated assumption")
        self.assertIn("curve number", refusal)
        self.assertIn("earlier turn", refusal)
        self.assertIsNotNone(refusal_for_inputs("Earlier message", "NEH table, C soil"))
        self.assertIsNone(refusal_for_inputs("user stated 90 mm in 6 h", "user states CN 78 as an assumption"))

    def test_the_tool_refuses_before_computing(self):
        out = calculate_design_flood(**{**BASE, "rainfall_source": ""}, rainfall_depth_mm=100)
        self.assertIn("rainfall_source", out["error"])

    def test_no_rainfall_at_all_is_refused_and_says_what_to_give(self):
        out = calculate_design_flood(**BASE)
        self.assertIn("rainfall_depth_mm", out["error"])
        self.assertIn("15", out["error"])

    def test_both_a_depth_and_maxima_are_refused(self):
        out = calculate_design_flood(**BASE, rainfall_depth_mm=100, annual_maxima_mm=MAXIMA, return_period_years=100)
        self.assertIn("not both", out["error"])

    def test_maxima_without_a_return_period_are_refused(self):
        self.assertIn("return_period_years", calculate_design_flood(**BASE, annual_maxima_mm=MAXIMA)["error"])

    def test_a_short_record_is_refused_with_the_remedy(self):
        out = calculate_design_flood(**BASE, annual_maxima_mm=[30, 40, 50], return_period_years=100)
        self.assertIn("at least 15", out["error"])

    def test_a_bad_curve_number_is_a_message_not_an_exception(self):
        out = calculate_design_flood(**{**BASE, "curve_number": 150}, rainfall_depth_mm=100)
        self.assertIn("curve number", out["error"])


class TestResult(unittest.TestCase):
    def test_a_stated_depth_gives_the_hand_runoff_and_a_peak_and_a_source_sentence_for_the_hydraulic_tool(self):
        out = calculate_design_flood(**BASE, rainfall_depth_mm=100)
        self.assertTrue(out["success"])
        self.assertAlmostEqual(out["runoff_mm"], 50.54, delta=0.01)
        self.assertGreater(out["peak_discharge_m3s"], 0)
        handoff = out["for_calculate_water_surface_profile"]
        self.assertEqual(handoff["discharge_m3s"], out["peak_discharge_m3s"])
        for phrase in ("curve number 80", "an explicit assumption of this test", "a stated design depth of this test", "100 mm over 6 h", "40 km2"):
            self.assertIn(phrase, handoff["discharge_source"])
        self.assertLessEqual(len(out["hydrograph_hour_m3s"]), 62)

    def test_a_fitted_depth_reports_the_fit_and_its_sample_size(self):
        out = calculate_design_flood(**BASE, annual_maxima_mm=MAXIMA, return_period_years=100)
        self.assertTrue(out["success"])
        self.assertEqual(out["rainfall_fit"]["sample_size"], 16)
        self.assertEqual(out["rainfall_fit"]["return_period_years"], 100.0)
        self.assertIn("Gumbel", out["rainfall_fit"]["distribution"])
        self.assertGreater(out["rainfall_mm"], max(MAXIMA) * 0.9)

    def test_the_limits_and_warnings_name_what_the_method_does_not_cover(self):
        out = calculate_design_flood(**BASE, rainfall_depth_mm=100)
        for phrase in ("small US agricultural", "transmission", "snowmelt", "Not validated"):
            self.assertIn(phrase, out["limits"] + " ".join(out["warnings"]))

    def test_the_alternating_block_pattern_needs_its_exponent(self):
        self.assertIn("exponent", calculate_design_flood(**BASE, rainfall_depth_mm=100, pattern="alternating_block")["error"])
        self.assertTrue(calculate_design_flood(**BASE, rainfall_depth_mm=100, pattern="alternating_block", exponent=0.5)["success"])


class TestRegistered(unittest.TestCase):
    def test_the_tool_is_registered(self):
        self.assertIn("calculate_design_flood", TOOL_REGISTRY)


if __name__ == "__main__":
    unittest.main()
