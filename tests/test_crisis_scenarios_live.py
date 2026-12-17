"""Real-QGIS run of the live crisis scenarios (PLAN-092): every scenario of docs/CRISIS_SCENARIOS.json is run from the committed snapshots (mode "cache": no network, so another organisation's outage cannot
fail this job) and must come out PASS with its map picture, dashboard and attribution file; one small scenario is also run in the default "live" mode, where the real services are tried first and the
snapshot is the fallback, and it must pass whichever of the two answered. Needs real qgis bindings; skips itself without them. Written without a local QGIS: CI's first run is its first execution."""
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

try:
    from qgis.core import QgsProject
    LIVE = True
except ImportError:
    LIVE = False

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))


@unittest.skipUnless(LIVE, "requires real QGIS")
class TestCrisisScenarios(unittest.TestCase):
    def setUp(self):
        from tests.test_network_units_live import _boot
        why = _boot()
        if why:
            self.skipTest(why)
        import crisis_data as cd
        self.cd = cd
        self.spec = json.loads((ROOT / "docs" / "CRISIS_SCENARIOS.json").read_text(encoding="utf-8"))
        self.out = tempfile.mkdtemp(prefix="cg_crisis_")
        self.addCleanup(shutil.rmtree, self.out, True)
        self.addCleanup(QgsProject.instance().clear)

    def _failed(self, summary):
        return [f"{c['what']} [{c['detail']}]" for c in summary["checks"] if not c["ok"]]

    def test_every_scenario_passes_from_the_snapshots_and_writes_its_products(self):
        import crisis_scenarios as cs
        summaries = cs.run_all(self.spec, self.out, None, "cache", self.cd.CACHE_DIR)
        self.assertEqual({s["id"] for s in summaries}, {s["id"] for s in self.spec["scenarios"]})
        for summary in summaries:
            with self.subTest(summary["id"]):
                self.assertEqual(summary["status"], "PASS", self._failed(summary))
                folder = Path(self.out) / summary["id"]
                for name in ("ATTRIBUTION.md", "summary.json"):
                    self.assertTrue((folder / name).is_file(), name)
                self.assertTrue(any(f.endswith(".png") for f in summary["files"]), summary["files"])
                self.assertTrue(any(f.endswith(".html") for f in summary["files"]), summary["files"])
                self.assertNotIn("live", summary["data_sources_used"])
        self.assertTrue((Path(self.out) / "RESULTS.csv").is_file())
        self.assertTrue((Path(self.out) / "provenance.json").is_file())

    def test_the_facility_scenarios_report_real_numbers_that_add_up(self):
        import crisis_scenarios as cs
        summaries = cs.run_all(self.spec, self.out, {"CS1-yemen-health-access", "CS5-lebanon-health-access"}, "cache", self.cd.CACHE_DIR)
        for summary in summaries:
            facts = summary["facts"]
            self.assertGreater(facts["facilities"], 100, summary["id"])
            self.assertLessEqual(facts["counted"], facts["facilities"], summary["id"])
            self.assertLessEqual(facts["thinnest"][1], facts["densest"][1], summary["id"])

    def test_a_scenario_in_live_mode_passes_whether_the_service_or_the_snapshot_answered(self):
        import crisis_scenarios as cs
        summaries = cs.run_all(self.spec, self.out, {"CS5-lebanon-health-access"}, "live", self.cd.CACHE_DIR)
        self.assertEqual(summaries[0]["status"], "PASS", self._failed(summaries[0]))
        for record in summaries[0]["provenance"]:
            self.assertIn(record["source"], ("live", "cache", "none"))
            if record["source"] == "none":
                self.assertFalse(record["snapshot_allowed"], record["key"])         # only a live-only item may be missing
        attribution = (Path(self.out) / "CS5-lebanon-health-access" / "ATTRIBUTION.md").read_text(encoding="utf-8")
        self.assertIn("OpenStreetMap contributors", attribution)
        self.assertTrue(os.path.isfile(Path(self.out) / "provenance.json"))


if __name__ == "__main__":
    unittest.main()
