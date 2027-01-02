"""Fixes from the evidence review of the v5 Haiku run (2027-01-02) in real QGIS: a real mouse click on Change, or on the layer list, opens the context
picker and leaves a log line; a tool result that lists a file that is not on disk is a failure by the time the model sees it."""
import os
import tempfile
import unittest
from unittest import mock

from tests.test_chat_widget_live import _boot_qgis, _FakeAgent, _pump

try:
    from qgis.core import QgsProject, QgsVectorLayer
    from qgis.PyQt.QtCore import QPoint, Qt, QTimer
    from qgis.PyQt.QtTest import QTest
    from qgis.PyQt.QtWidgets import QApplication
    LIVE = True
except ImportError:
    LIVE = False


@unittest.skipUnless(LIVE, "requires real QGIS")
class TestChangeOpensThePicker(unittest.TestCase):
    """C53A: the tester's clicks on Change opened no window on the PC."""

    def setUp(self):
        _boot_qgis()
        QgsProject.instance().removeAllMapLayers()
        self.addCleanup(QgsProject.instance().removeAllMapLayers)
        root = QgsProject.instance().layerTreeRoot()
        for group in ("Boundaries", "Old"):
            layer = QgsVectorLayer("Polygon?crs=EPSG:4326&field=n:integer", "Jordan ADM1", "memory")
            QgsProject.instance().addMapLayer(layer, False)
            (root.findGroup(group) or root.addGroup(group)).addLayer(layer)
        from cartogen_ai.core.ui.dock_widget import CartogenAiDockWidget
        self.agent = _FakeAgent(script=[])
        self.dock = CartogenAiDockWidget(agent_provider=lambda: self.agent)
        self.dock.resize(440, 700)
        self.dock.show()
        self.addCleanup(self.dock.close)
        self.dock.refresh_context_row()
        _pump(200)

    def _click_and_see(self, widget, point=None):
        seen = []

        def look():
            modal = QApplication.activeModalWidget()
            seen.append(type(modal).__name__ if modal else None)
            if modal:
                modal.reject()
        QTimer.singleShot(700, look)
        with mock.patch("cartogen_ai.core.ui.chat_tab_widget.log_event") as logged:
            QTest.mouseClick(widget, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, point or widget.rect().center())
            _pump(1200, until=lambda: bool(seen))
        statuses = [c.kwargs.get("status") for c in logged.call_args_list if c.args and c.args[0] == "context_picker"]
        return seen, statuses

    def test_a_mouse_click_on_change_opens_the_picker_and_is_logged(self):
        seen, statuses = self._click_and_see(self.dock.context_row.change)
        self.assertEqual(seen, ["LayerContextPickerDialog"])
        self.assertEqual(statuses, ["opening", "cancelled"])

    def test_a_click_on_the_layer_list_opens_it_too(self):
        seen, _ = self._click_and_see(self.dock.context_row.summary, QPoint(5, 5))
        self.assertEqual(seen, ["LayerContextPickerDialog"])


@unittest.skipUnless(LIVE, "requires real QGIS")
class TestAToolResultWithAMissingFileFails(unittest.TestCase):
    """C47A: the reply named three atlas pages that were never written."""

    def test_the_result_gate_turns_it_into_a_failure(self):
        _boot_qgis()
        from cartogen_ai.core.agent import result_gate
        gone = os.path.join(tempfile.mkdtemp(prefix="cartogen_gone_"), "District_1.pdf")
        result = result_gate.attach_checks("export_layout_atlas", {"success": True, "output_files": [gone]}, "PUBLISH")
        self.assertFalse(result["success"])
        self.assertEqual(result["missing_files"], [gone])


if __name__ == "__main__":
    unittest.main()
