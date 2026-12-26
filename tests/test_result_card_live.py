"""Phase 7c (UI-13, UI-14), real QGIS (CI live job): result cards built from checked receipts, in the dock's card tray.

The card's facts come from the project (the layer found by ID and read again, its source file looked for on disk, the project's saved
state), not from the tool's numbers or the reply text."""
import json
import os
import shutil
import tempfile
import unittest

from tests.test_chat_widget_live import _boot_qgis, _FakeAgent, _pump

try:
    from qgis.core import QgsProject, QgsVectorLayer
    from qgis.PyQt.QtCore import Qt
    from qgis.PyQt.QtTest import QTest
    from qgis.PyQt.QtWidgets import QApplication, QPushButton
    LIVE = True
except ImportError:
    LIVE = False


def _geojson(path, count):
    features = [{"type": "Feature", "properties": {"id": i}, "geometry": {"type": "Point", "coordinates": [35.9 + i / 10, 31.9]}}
                for i in range(count)]
    with open(path, "w", encoding="utf-8") as handle:
        json.dump({"type": "FeatureCollection", "features": features}, handle)


@unittest.skipUnless(LIVE, "requires real QGIS")
class TestResultCards(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _boot_qgis()
        from cartogen_ai.core.ui.dock_widget import CartogenAiDockWidget
        cls.DockCls = CartogenAiDockWidget

    def setUp(self):
        from cartogen_ai.core.agent.chat_persistence import clear_saved_chat_history
        clear_saved_chat_history()
        QgsProject.instance().removeAllMapLayers()
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.agent = _FakeAgent(script=[])
        self.dock = self.DockCls(agent_provider=lambda: self.agent)
        self.dock.resize(480, 700)
        self.dock.show()
        self.addCleanup(self.dock.close)
        QApplication.processEvents()
        self.ct = self.dock.chat_tab_widget
        self.ct.result_cards.snapshot_layers()

    def _saved_layer(self, name="Jordan ADM1", count=2):
        path = os.path.join(self.dir, "data.geojson")
        _geojson(path, count)
        layer = QgsVectorLayer(path, name, "ogr")
        self.assertTrue(layer.isValid())
        QgsProject.instance().addMapLayer(layer)
        self.assertTrue(QgsProject.instance().write(os.path.join(self.dir, "p.qgz")))
        self.addCleanup(QgsProject.instance().clear)
        return layer, path

    def test_a_saved_layer_shows_the_count_read_from_the_layer_and_verified_and_saved(self):
        layer, _path = self._saved_layer()
        calls = [("load_vector_layer", {}, {"success": True, "layer_name": "Jordan ADM1", "feature_count": 99, "layer_id": layer.id(),
                                            "geometry_type": "Point", "crs": "EPSG:4326"})]
        cards = self.ct.result_cards.show_turn(calls, "Added Jordan ADM1.")
        self.assertEqual(len(cards), 1)
        card = cards[0]
        texts = [label.text() for _kind, label in card.line_labels]
        self.assertEqual(card.heading.text(), "Jordan ADM1 · Added to map")
        self.assertIn("2 features", texts, "the count is the layer's own, not the 99 the tool returned")
        self.assertIn("Project source: verified & saved", texts)
        self.assertIn(card, self.ct.conversation.cards())
        self.assertEqual(list(card.buttons), ["Zoom to layer", "Details", "Print map"])
        self.assertFalse(card.buttons["Zoom to layer"].isDefault())
        self.assertEqual(card.accessibleName(), "Result: Jordan ADM1 added to map")
        self.assertEqual(self.ct.conversation._last_announcement, card.accessibleName())

    def test_a_missing_source_turns_the_card_into_a_failure_and_retry_only_fills_the_box(self):
        layer, path = self._saved_layer()
        self.ct._last_user_request = "Load Jordan ADM1"
        os.remove(path)
        calls = [("load_vector_layer", {}, {"success": True, "layer_name": "Jordan ADM1", "layer_id": layer.id(), "feature_count": 2})]
        card = self.ct.result_cards.show_turn(calls, "", "Load Jordan ADM1")[0]
        self.assertEqual(card.kind, "failure")
        self.assertEqual(card.heading.text(), "Couldn't add Jordan ADM1")
        self.assertIn("Source file is missing.", [label.text() for _k, label in card.line_labels])
        QTest.mouseClick(card.buttons["Retry"], Qt.MouseButton.LeftButton)
        self.assertEqual(self.ct.input_edit.toPlainText(), "Try again: Load Jordan ADM1")
        self.assertEqual(self.agent.client.calls, 0, "Retry never sends")

    def test_a_memory_layer_is_a_warning_and_print_map_only_fills_the_box(self):
        layer = QgsVectorLayer("Point?crs=EPSG:4326", "Buffers", "memory")
        QgsProject.instance().addMapLayer(layer)
        cards = self.ct.result_cards.show_receipts([{
            "tool": "buffer_layer", "outcome": "succeeded", "action": "added_layer", "layer_id": layer.id(), "layer_name": "Buffers",
            "qualifier": "", "feature_count": 3, "count_unit": "", "key_count": None, "geometry": "", "crs": "", "source": "", "license": "",
            "output_path": "", "sha256": "", "size_bytes": None, "scope": {}, "warnings": [], "error": "", "done_so_far": [],
            "storage": "memory", "checks": {"reopened_ok": True, "project_saved": False}}])
        card = cards[-1]
        self.assertEqual(card.kind, "warning")
        self.assertIn("Temporary layer, not saved. It is lost when QGIS closes.", [label.text() for _k, label in card.line_labels])
        QTest.mouseClick(card.buttons["Print map"], Qt.MouseButton.LeftButton)
        self.assertEqual(self.ct.input_edit.toPlainText(), "Make a print map of Buffers")

    def test_a_layer_that_was_there_before_the_turn_gets_no_added_card(self):
        layer, _path = self._saved_layer()
        self.ct.result_cards.snapshot_layers()
        calls = [("set_layer_style", {}, {"success": True, "layer_name": "Jordan ADM1", "layer_id": layer.id(), "feature_count": 2})]
        self.assertEqual(self.ct.result_cards.show_turn(calls, ""), [])

    def test_a_reply_with_another_count_shows_the_mismatch_line(self):
        layer, _path = self._saved_layer(count=3)
        calls = [("load_vector_layer", {}, {"success": True, "layer_name": "Jordan ADM1", "layer_id": layer.id(), "feature_count": 3})]
        card = self.ct.result_cards.show_turn(calls, "I added 12 features to the map.")[0]
        self.assertEqual(card.line_labels[0][1].text(), "This reply doesn't match the tool result below.")

    def test_sending_the_next_message_freezes_the_card_into_the_transcript_with_no_buttons(self):
        layer, _path = self._saved_layer()
        calls = [("load_vector_layer", {}, {"success": True, "layer_name": "Jordan ADM1", "layer_id": layer.id(), "feature_count": 2})]
        card = self.ct.result_cards.show_turn(calls, "")[0]
        self.ct.result_cards.freeze_all()
        self.assertEqual(self.ct.result_cards.cards, [])
        self.assertNotIn(card, self.ct.conversation.cards())
        self.assertIn("Jordan ADM1 · Added to map", self.ct.chat_browser.toPlainText())
        _pump(50)
        self.assertEqual([b for b in self.ct.conversation.findChildren(QPushButton) if b.text() == "Zoom to layer"], [])

    def test_a_confirmed_edit_shows_a_result_card_instead_of_the_text_line(self):
        layer = QgsVectorLayer("Point?crs=EPSG:4326&field=id:integer", "X", "memory")
        QgsProject.instance().addMapLayer(layer)
        self.agent.task_manager.create_plan("Severity index", ["Calculate severity"])
        task = self.agent.task_manager.tasks[0]
        self.agent.task_manager.set_task_preview(task["id"], code_snippet="", rationale="Adds a field.", is_destructive=True)
        task["pending_tool"], task["pending_args"] = "field_calculator", {"layer_name": "X", "new_field": "severity"}
        self.ct._show_safety_gate_in_chat(self.agent)
        gate = self.ct.gate_cards.open_cards()[str(task["id"])]
        QTest.mouseClick(gate.primary, Qt.MouseButton.LeftButton)
        self.assertEqual(len(self.ct.result_cards.cards), 1)
        self.assertEqual(self.ct.result_cards.cards[0].heading.text(), "X · Edited")
        self.assertNotIn("Confirmed & executed", self.ct.chat_browser.toPlainText())

    def test_new_chat_discards_the_cards(self):
        layer, _path = self._saved_layer()
        calls = [("load_vector_layer", {}, {"success": True, "layer_name": "Jordan ADM1", "layer_id": layer.id(), "feature_count": 2})]
        self.ct.result_cards.show_turn(calls, "")
        self.ct._reset_chat_state()
        self.assertEqual(self.ct.result_cards.cards, [])
        self.assertNotIn("Jordan ADM1 · Added to map", self.ct.chat_browser.toPlainText())


if __name__ == "__main__":
    unittest.main()
