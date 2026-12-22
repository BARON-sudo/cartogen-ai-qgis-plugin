"""#304 (rc40 hand test): a default is injected as "Given: slot = value" only for a task whose tools can use that slot."""
import unittest

from cartogen_ai.core.agent import task_matcher as tm


class TestDefaultsOnlyWhereUsed(unittest.TestCase):
    def test_threshold_is_not_injected_for_a_ranking_chain(self):
        entry = {"tools": ["optimal_hub_siting", "apply_categorized_style"]}
        self.assertEqual(tm.defaults(["threshold"], entry), {})

    def test_threshold_is_injected_for_a_service_area_chain(self):
        entry = {"tools": ["calculate_service_area"]}
        self.assertEqual(tm.defaults(["threshold"], entry), {"threshold": "5 km"})

    def test_imagery_is_not_injected_for_classifying_a_loaded_raster(self):
        entry = {"tools": ["unsupervised_classification"]}
        self.assertEqual(tm.defaults(["imagery"], entry), {})

    def test_imagery_is_injected_when_the_chain_fetches_imagery(self):
        entry = {"tools": ["search_stac_satellite_imagery", "calculate_ndvi"]}
        self.assertIn("imagery", tm.defaults(["imagery"], entry))

    def test_other_slots_and_the_no_entry_call_keep_the_old_behaviour(self):
        self.assertEqual(tm.defaults(["admin_level"], {"tools": ["x"]}), {"admin_level": "admin2"})
        self.assertIn("threshold", tm.defaults(["threshold"]))


class TestAreaOnAnEmptyProject(unittest.TestCase):
    """rc22: on a project with no layers the area cannot default to 'the current canvas extent', so it must be asked; with a layer loaded it still defaults, and with no layer list at all (no context) the old behaviour holds."""

    def test_an_empty_project_cannot_default_its_area(self):
        entry = {"tools": ["calculate_service_area"]}
        self.assertEqual(tm.unresolvable(["aoi"], layer_names=[]), ["aoi"])
        self.assertEqual(tm.defaults(["aoi"], entry, layer_names=[]), {})

    def test_a_loaded_layer_or_no_context_keeps_the_default(self):
        entry = {"tools": ["calculate_service_area"]}
        self.assertEqual(tm.unresolvable(["aoi"], layer_names=["roads"]), [])
        self.assertEqual(tm.unresolvable(["aoi"]), [])
        self.assertIn("aoi", tm.defaults(["aoi"], entry, layer_names=["roads"]))


class TestGenericHazardRequestIsNotAskedWhichHazard(unittest.TestCase):
    """Haiku run 2026-12-20, L6: 'Make an interactive hazard dashboard for that area with no basemap' matched task 26.07 and the agent asked 'Which hazard specifically?'."""

    def _missing(self, query):
        entry = tm.match("Make an interactive hazard dashboard for that area with no basemap")[0][0]
        self.assertEqual(entry["id"], "26.07")                      # 'Produce hazard maps', slots aoi + hazard_type
        return tm.missing_slots(entry, query, context={"aoi": "canvas"})

    def test_a_hazard_dashboard_or_watch_needs_no_hazard_named(self):
        for q in ("Make an interactive hazard dashboard for that area with no basemap", "Show a multi-hazard overview", "Produce hazard maps for all hazards",
                  # the L6 card's step 3 since the rc24 rerun (PLAN-113) names its box
                  "Make an interactive hazard dashboard for the same box (longitude 34 to 60, latitude 12 to 42) with no basemap."):
            self.assertNotIn("hazard_type", self._missing(q), q)

    def test_a_bare_hazard_map_still_asks_which_hazard(self):
        self.assertIn("hazard_type", self._missing("Produce hazard maps"))


if __name__ == "__main__":
    unittest.main()
