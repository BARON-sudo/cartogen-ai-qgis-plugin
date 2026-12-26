"""LR-1 (row E1, the privacy check): did rename_layer ever run without a confirm click after the cloud-send gate stopped a call? Reproduced on 2026-12-01 in real QGIS 4.2.2, in a SAVED project
with Cloud data protection = Block, through the real dispatcher (`CartogenAi._real_execute_tool`, `execute_confirmed`):
  * a rename of a SENSITIVE layer returns a confirmation card and the layer keeps its name;
  * two such cards pending, only the first confirmed: only the first layer is renamed;
  * a rename of an untagged layer runs with no card (by design: a name is not protected data). Changed 2026-12-26 by the owner's R29 decision:
    it now asks once per conversation (PLAN-123).
It found no run-without-click path, so LR-1 is cleared at the tool level. What it cannot show: what the model did in the tester's chat, and the Windows build."""
import os
import tempfile
import unittest
from types import SimpleNamespace

try:
    from qgis.core import QgsFeature, QgsGeometry, QgsProject, QgsSettings, QgsVectorLayer
    LIVE = True
except ImportError:
    LIVE = False

CLOUD = SimpleNamespace(base_url="https://generativelanguage.googleapis.com/v1beta")


def _layer(name):
    layer = QgsVectorLayer("Polygon?crs=EPSG:4326&field=name:string", name, "memory")
    feature = QgsFeature(layer.fields())
    feature.setGeometry(QgsGeometry.fromWkt("POLYGON((0 0,1 0,1 1,0 1,0 0))"))
    feature.setAttributes(["a"])
    layer.dataProvider().addFeatures([feature])
    QgsProject.instance().addMapLayer(layer)
    return layer


@unittest.skipUnless(LIVE, "requires real QGIS")
class TestRenameNeverRunsPastTheGate(unittest.TestCase):
    def setUp(self):
        from cartogen_ai.core.agent import agent_orchestrator as agent_mod
        from cartogen_ai.core.models import sensitivity
        from cartogen_ai.infrastructure.settings_keys import SETTINGS_EGRESS_GATE_MODE
        from tests.test_network_units_live import _boot
        why = _boot()
        if why:
            self.skipTest(why)
        QgsProject.instance().clear()
        self.addCleanup(QgsProject.instance().clear)
        settings = QgsSettings()
        previous = settings.value(SETTINGS_EGRESS_GATE_MODE, "off")
        settings.setValue(SETTINGS_EGRESS_GATE_MODE, "enforce")
        self.addCleanup(settings.setValue, SETTINGS_EGRESS_GATE_MODE, previous)
        self.first, self.second, self.plain = _layer("first_src"), _layer("second_src"), _layer("plain_src")
        for layer in (self.first, self.second):
            self.assertTrue(sensitivity.set_layer_sensitivity(layer, "SENSITIVE", "LR-1"))
        QgsProject.instance().write(os.path.join(tempfile.mkdtemp(), "saved.qgz"))      # a SAVED project, as the report said
        self.agent = agent_mod.CartogenAi()
        self.agent.client = CLOUD

    @staticmethod
    def _names():
        return sorted(layer.name() for layer in QgsProject.instance().mapLayers().values())

    def test_a_rename_of_a_protected_layer_waits_for_a_card_and_changes_nothing(self):
        out = self.agent._real_execute_tool("rename_layer", {"old_name": "first_src", "new_name": "first_new"})
        self.assertEqual(out.get("status"), "PREVIEW_REQUIRED", out)
        self.assertEqual(self._names(), ["first_src", "plain_src", "second_src"])

    def test_confirming_one_card_renames_only_that_layer(self):
        for old, new in (("first_src", "first_new"), ("second_src", "second_new")):
            self.assertEqual(self.agent._real_execute_tool("rename_layer", {"old_name": old, "new_name": new}).get("status"), "PREVIEW_REQUIRED")
        done = self.agent.execute_confirmed("rename_layer", {"old_name": "first_src", "new_name": "first_new"})
        self.assertTrue(done.get("success"), done)
        self.assertEqual(self._names(), ["first_new", "plain_src", "second_src"])

    def test_an_untagged_layer_asks_once_then_renames(self):
        # Owner decision 2026-12-26 (R29, phase 6b, PLAN-123): an untagged layer's first call to a cloud provider waits for the person's confirmation;
        # it renamed with no card before. Confirmed once, the layer is not asked about again in the conversation.
        out = self.agent._real_execute_tool("rename_layer", {"old_name": "plain_src", "new_name": "plain_new"})
        self.assertEqual(out.get("status"), "PREVIEW_REQUIRED", out)
        self.assertIn("plain_src", self._names())
        done = self.agent.execute_confirmed("rename_layer", {"old_name": "plain_src", "new_name": "plain_new"})
        self.assertTrue(done.get("success"), done)
        self.assertIn("plain_new", self._names())
