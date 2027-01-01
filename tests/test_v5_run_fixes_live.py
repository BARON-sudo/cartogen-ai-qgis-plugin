"""Fixes from the v5 Haiku run of 2027-01-02 (PLAN-131) in real QGIS: a load's card has its geometry line, the kit makes the Settings window as narrow as it goes,
and a slowed step of the real agent waits and then runs."""
import os
import sys
import tempfile
import unittest

try:
    from qgis.core import QgsProject, QgsVectorLayer
    QGIS_LIVE_AVAILABLE = True
except ImportError:
    QGIS_LIVE_AVAILABLE = False

TOOLS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools")


def _boot():
    from tests.test_chat_widget_live import _boot_qgis
    return _boot_qgis()


@unittest.skipUnless(QGIS_LIVE_AVAILABLE, "requires real QGIS")
class TestTheLoadCardHasItsGeometryLine(unittest.TestCase):
    """C54A: add_layer_from_path names no geometry or CRS, so the card showed neither. The checked receipt reads both from the layer."""

    def setUp(self):
        _boot()
        QgsProject.instance().clear()
        self.addCleanup(QgsProject.instance().clear)

    def test_geometry_and_crs_come_from_the_layer(self):
        from cartogen_ai.core.agent import receipt as rc
        from cartogen_ai.core.ui import result_model as rm
        path = os.path.join(tempfile.mkdtemp(prefix="cartogen_v5_"), "smoke.geojson")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write('{"type":"FeatureCollection","features":[{"type":"Feature","properties":{"n":1},"geometry":{"type":"Polygon","coordinates":[[[35,31],[36,31],[36,32],[35,31]]]}}]}')
        layer = QgsVectorLayer(path, "smoke_admin", "ogr")
        QgsProject.instance().addMapLayer(layer)
        built = rc.build_receipt("add_layer_from_path", {"file_path": path}, {"success": True, "layer_name": "smoke_admin"}, new_layer_ok=True)
        checked = rc.verify_receipt(built, rc.qgis_lookup, existing_ids=set())
        self.assertEqual((checked["geometry"], checked["crs"]), ("Polygon", "EPSG:4326"))
        self.assertIn(("plain", "Geometry: polygon · EPSG:4326"), rm.lines(checked))


@unittest.skipUnless(QGIS_LIVE_AVAILABLE, "requires real QGIS")
class TestTheKitNarrowsTheSettingsWindow(unittest.TestCase):
    def test_narrow_then_normal(self):
        _boot()
        sys.path.insert(0, TOOLS)
        self.addCleanup(sys.path.remove, TOOLS)
        import kit_requests
        from cartogen_ai.core.ui.settings_dialog import CartogenAiSettingsDialog
        dialog = CartogenAiSettingsDialog()
        dialog.resize(900, 700)
        dialog.show()
        self.addCleanup(dialog.reject)
        said = kit_requests.set_window("narrow")
        self.assertEqual(dialog.width(), dialog.minimumWidth(), said)
        self.assertIn(f"{dialog.minimumWidth()} px wide", said)
        kit_requests.set_window("normal")
        self.assertGreaterEqual(dialog.width(), dialog.minimumWidth())


@unittest.skipUnless(QGIS_LIVE_AVAILABLE, "requires real QGIS")
class TestTheRealAgentCanBeSlowed(unittest.TestCase):
    def test_the_pause_finds_the_agent_and_its_stop_signal(self):
        _boot()
        sys.path.insert(0, TOOLS)
        self.addCleanup(sys.path.remove, TOOLS)
        import kit_requests
        from cartogen_ai.core.agent.agent_orchestrator import CartogenAi
        kit_requests.set_tool_pause(0)                          # whatever an earlier test left
        original = CartogenAi._execute_tool
        self.addCleanup(kit_requests.set_tool_pause, 0)
        self.assertIn("waits", kit_requests.set_tool_pause(0.2))
        self.assertIsNot(CartogenAi._execute_tool, original)
        from cartogen_ai.core import cancel_signal
        token = cancel_signal.begin(lambda: True)
        try:
            self.assertEqual(kit_requests._slow_execute_tool(object(), "buffer_analysis", "{}"), {"success": False, "error": kit_requests.STOPPED})
        finally:
            cancel_signal.end(token)
        kit_requests.set_tool_pause(0)
        self.assertIs(CartogenAi._execute_tool, original)


if __name__ == "__main__":
    unittest.main()
