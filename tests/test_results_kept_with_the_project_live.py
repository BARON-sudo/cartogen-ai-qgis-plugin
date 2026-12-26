"""R05 (merged register N4), real QGIS in the CI live job, through the real dispatcher (CartogenAi._real_execute_tool): a tool's memory-layer
result is written into the project's results GeoPackage right after the call when the project is saved, or at the first save_project when it
is not, and comes back with its features when the saved .qgz is reopened. 1.20.0 left it in memory (about 28 tools), so it reopened EMPTY.
Offline half: tests/test_r05_results_kept_with_the_project.py."""
import os
import shutil
import tempfile
import unittest

from tests.test_network_units_live import QGIS_LIVE_AVAILABLE, _boot

if QGIS_LIVE_AVAILABLE:
    from qgis.core import QgsProject

_SAMPLE = {"strata_layer": "strata", "stratum_field": "name", "population_attribute": "hh", "seed": 5}


def _reopened_count(path, name):
    reader = QgsProject()
    assert reader.read(path), path
    layers = reader.mapLayersByName(name)
    assert layers, name
    return layers[0].featureCount() if layers[0].isValid() else -1


@unittest.skipUnless(QGIS_LIVE_AVAILABLE, "needs real qgis.core bindings")
class TestResultsKeptWithTheProject(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        why = _boot()
        if why:
            raise unittest.SkipTest(why)

    def setUp(self):
        from cartogen_ai.core.agent import agent_orchestrator as agent_mod
        from tests.test_sampling_tools_live import _strata
        QgsProject.instance().clear()
        self.addCleanup(QgsProject.instance().clear)
        self.tmp = tempfile.mkdtemp(prefix="cg_r05_")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        QgsProject.instance().addMapLayer(_strata())
        self.agent = agent_mod.CartogenAi()
        self.agent._unconfirmed_untagged = lambda name, args: []  # PLAN-123: the untagged-layer question is not what this test checks

    def _sample(self):
        res = self.agent._real_execute_tool("design_sampling_frame", dict(_SAMPLE))
        self.assertTrue(res.get("success"), res)
        layer = QgsProject.instance().mapLayersByName("survey_sample")[0]
        return res, layer

    def test_a_result_in_a_saved_project_is_kept_right_away(self):
        path = os.path.join(self.tmp, "saved.qgz")
        QgsProject.instance().setFileName(path)
        self.assertTrue(QgsProject.instance().write())
        res, layer = self._sample()
        self.assertIn("survey_sample", res.get("saved_with_project", []), res)
        self.assertEqual(layer.providerType(), "ogr")
        drawn = layer.featureCount()
        self.assertGreater(drawn, 0)
        self.assertTrue(QgsProject.instance().write())
        self.assertEqual(_reopened_count(path, "survey_sample"), drawn)

    def test_a_result_made_before_the_first_save_is_kept_at_that_save(self):
        res, layer = self._sample()
        self.assertIn("survey_sample", res.get("temporary_layers", []), res)
        drawn = layer.featureCount()
        path = os.path.join(self.tmp, "first.qgz")
        saved = self.agent._real_execute_tool("save_project", {"output_path": path})
        self.assertTrue(saved.get("success"), saved)
        self.assertIn("survey_sample", saved.get("results_saved_into_project", []), saved)
        self.assertEqual(_reopened_count(path, "survey_sample"), drawn)


if __name__ == "__main__":
    unittest.main()
