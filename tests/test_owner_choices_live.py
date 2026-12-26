"""Phase 6b of the 1.20.1 task list (PLAN-123), live QGIS: in a real project with a cloud provider selected, a call that reads an untagged layer
waits for the person's confirmation once per conversation (R29, the owner's "warn the user and ask the confirmation of the user"), and a
layer tagged PUBLIC is not asked about. CI-only: the Docker QGIS run is the execution evidence."""
import unittest
from types import SimpleNamespace

try:
    from qgis.core import QgsFeature, QgsGeometry, QgsProject, QgsSettings, QgsVectorLayer
    LIVE = True
except ImportError:
    LIVE = False

CLOUD = SimpleNamespace(base_url="https://generativelanguage.googleapis.com/v1beta")
LOCAL = SimpleNamespace(base_url="http://localhost:11434/v1")


def _layer(name):
    layer = QgsVectorLayer("Point?crs=EPSG:4326&field=name:string", name, "memory")
    feature = QgsFeature(layer.fields())
    feature.setGeometry(QgsGeometry.fromWkt("POINT(1 1)"))
    feature.setAttributes(["a"])
    layer.dataProvider().addFeatures([feature])
    QgsProject.instance().addMapLayer(layer)
    return layer


@unittest.skipUnless(LIVE, "requires real QGIS")
class TestUntaggedLayersAskFirst(unittest.TestCase):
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
        settings.setValue(SETTINGS_EGRESS_GATE_MODE, "warn")
        self.addCleanup(settings.setValue, SETTINGS_EGRESS_GATE_MODE, previous)
        _layer("plain_sites")
        self.assertTrue(sensitivity.set_layer_sensitivity(_layer("public_sites"), "PUBLIC", "phase 6b"))
        self.agent = agent_mod.CartogenAi()
        self.agent.client = CLOUD

    def _fields(self, name):
        """The tool's result as a dict: get_attributes answers with a list of fields when it runs."""
        out = self.agent._real_execute_tool("get_attributes", {"layer_name": name})
        return out if isinstance(out, dict) else {"fields": out}

    def test_an_untagged_layer_waits_for_the_card_once_per_conversation(self):
        out = self._fields("plain_sites")
        self.assertEqual(out.get("status"), "PREVIEW_REQUIRED", out)
        self.assertIn("no sensitivity tag", out.get("rationale", ""))
        done = self.agent.execute_confirmed("get_attributes", {"layer_name": "plain_sites"})
        done = done if isinstance(done, dict) else {"fields": done}
        self.assertNotEqual(done.get("status"), "PREVIEW_REQUIRED", done)
        self.assertNotIn("error", done)
        self.assertNotEqual(self._fields("plain_sites").get("status"), "PREVIEW_REQUIRED")
        self.agent.clear_history()
        self.assertEqual(self._fields("plain_sites").get("status"), "PREVIEW_REQUIRED")

    def test_a_public_layer_and_a_local_provider_are_not_asked_about(self):
        self.assertNotEqual(self._fields("public_sites").get("status"), "PREVIEW_REQUIRED")
        self.agent.client = LOCAL
        self.assertNotEqual(self._fields("plain_sites").get("status"), "PREVIEW_REQUIRED")


if __name__ == "__main__":
    unittest.main()
