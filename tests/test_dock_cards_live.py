"""Phase 7b (UI-08 to UI-12, UI-15), real QGIS (CI live job): the conversation scroll area with its card tray, the confirmation and privacy
cards as real widgets, the welcome block, the notice banner, the context row by layer ID, and the Stopped card."""
import unittest

from tests.test_chat_widget_live import _boot_qgis, _FakeAgent, _pump

try:
    from qgis.core import QgsProject, QgsVectorLayer
    from qgis.PyQt.QtCore import Qt
    from qgis.PyQt.QtTest import QTest
    from qgis.PyQt.QtWidgets import QApplication
    LIVE = True
except ImportError:
    LIVE = False


def _pending(agent, tool="field_calculator", args=None, **extra):
    agent.task_manager.create_plan("Severity index", ["Calculate severity"])
    task = agent.task_manager.tasks[0]
    agent.task_manager.set_task_preview(task["id"], code_snippet="", rationale="Adds a numeric severity field.", is_destructive=True)
    task["pending_tool"] = tool
    task["pending_args"] = args if args is not None else {"layer_name": "X", "new_field": "severity"}
    task.update(extra)
    return task


@unittest.skipUnless(LIVE, "requires real QGIS")
class TestDockCards(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _boot_qgis()
        from cartogen_ai.core.ui.dock_widget import CartogenAiDockWidget
        cls.DockCls = CartogenAiDockWidget

    def setUp(self):
        from cartogen_ai.core.agent.chat_persistence import clear_saved_chat_history
        clear_saved_chat_history()
        QgsProject.instance().removeAllMapLayers()
        self.agent = _FakeAgent(script=[])
        self.dock = self.DockCls(agent_provider=lambda: self.agent)
        self.dock.resize(480, 700)
        self.dock.show()
        self.addCleanup(self.dock.close)
        QApplication.processEvents()
        self.ct = self.dock.chat_tab_widget

    # ---- confirmation and privacy cards --------------------------------------------------------------------------------------------
    def test_the_card_is_a_widget_whose_button_names_the_act_and_is_never_the_default(self):
        task = _pending(self.agent, "delete_features", {"layer_name": "roads", "feature_ids": list(range(14))})
        self.ct._show_safety_gate_in_chat(self.agent)
        card = self.ct.gate_cards.open_cards()[str(task["id"])]
        self.assertEqual(card.primary.text(), "Delete 14 features")
        self.assertFalse(card.primary.isDefault())
        self.assertFalse(card.primary.autoDefault())
        self.assertIn(card, self.ct.conversation.cards())
        self.assertTrue(card.primary.accessibleName())
        _pump(100)
        self.assertIs(QApplication.focusWidget(), card.heading, "focus moves to the heading so a screen reader reads it")

    def test_enter_in_the_composer_never_approves_a_card(self):
        task = _pending(self.agent)
        self.ct._show_safety_gate_in_chat(self.agent)
        self.ct.input_edit.setFocus()
        QTest.keyClick(self.ct.input_edit, Qt.Key.Key_Return)
        self.assertEqual(self.agent.real_execute_tool_calls, [])
        self.assertIn(str(task["id"]), self.ct.gate_cards.open_cards())

    def test_the_privacy_card_names_the_host_and_only_its_button_approves(self):
        self.agent.client.base_url = "https://openrouter.ai/api/v1"
        task = _pending(self.agent, "execute_pyqgis_script", {"code": "pass"}, egress_override=True)
        self.ct._show_safety_gate_in_chat(self.agent)
        card = self.ct.gate_cards.open_cards()[str(task["id"])]
        self.assertEqual(card.primary.text(), "Send to cloud once")
        self.assertIn(("Where", "openrouter.ai"), [(n.text(), t.text()) for n, t in card.row_labels])
        QTest.mouseClick(card.primary, Qt.MouseButton.LeftButton)
        self.assertEqual(len(self.agent.real_execute_tool_calls), 1)

    def test_a_newer_card_cancels_the_older_one_and_says_so(self):
        first = _pending(self.agent)
        self.ct._show_safety_gate_in_chat(self.agent)
        second = self.agent.task_manager.add_task("Preview delete")["task"]
        self.agent.task_manager.set_task_preview(second["id"], code_snippet="", rationale="r", is_destructive=True)
        second["pending_tool"], second["pending_args"] = "delete_features", {"layer_name": "X"}
        self.ct.gate_cards.show(second)
        self.assertNotIn(str(first["id"]), self.ct.gate_cards.open_cards())
        self.assertIn("Cancelled: replaced by a newer request", self.ct.chat_browser.toPlainText())

    def test_cancel_changes_nothing_and_leaves_one_muted_line(self):
        task = _pending(self.agent)
        self.ct._show_safety_gate_in_chat(self.agent)
        QTest.mouseClick(self.ct.gate_cards.open_cards()[str(task["id"])].cancel, Qt.MouseButton.LeftButton)
        self.assertEqual(self.agent.real_execute_tool_calls, [])
        self.assertEqual(self.ct.chat_browser.toPlainText().count("Cancelled. Nothing was changed."), 1)

    def test_an_expired_card_cannot_run(self):
        task = _pending(self.agent)
        task["updated_at"] = "2000-01-01T00:00:00+00:00"
        self.ct._show_safety_gate_in_chat(self.agent)
        card = self.ct.gate_cards.open_cards()[str(task["id"])]
        QTest.mouseClick(card.primary, Qt.MouseButton.LeftButton)
        self.assertEqual(self.agent.real_execute_tool_calls, [])
        self.assertFalse(card.primary.isEnabled())
        self.assertEqual(card.expiry.text(), "Expired. Ask again to redo this step.")

    # ---- welcome and notice ----------------------------------------------------------------------------------------------------------
    def test_the_welcome_block_fits_60_percent_at_360_by_600_and_goes_with_the_first_message(self):
        self.dock.notice_banner.hide()             # a dependency notice is a separate line above; the rule is for the conversation area
        self.dock.resize(360, 600)
        QApplication.processEvents()
        welcome = self.ct._welcome
        _pump(100)
        self.assertLessEqual(welcome.height(), 0.6 * self.ct.conversation.viewport().height())
        self.assertTrue(all(row.isVisible() for row in welcome.rows), "the three starters stay")
        self.ct._add_message("user", "hello")
        self.assertIsNone(self.ct._welcome)

    def test_the_dependency_notice_is_a_banner_not_a_chat_message(self):
        self.dock.notice_banner.show_notice("**Optional packages missing:** docx (documents).\n\nThe steps.\n\nThen restart QGIS.")
        self.assertTrue(self.dock.notice_banner.isVisible())
        self.assertEqual(self.dock.notice_banner.text.text(), "Optional packages missing: docx (documents).")
        QTest.mouseClick(self.dock.notice_banner.dismiss, Qt.MouseButton.LeftButton)
        self.assertFalse(self.dock.notice_banner.isVisible())

    # ---- context row -----------------------------------------------------------------------------------------------------------------
    def test_two_layers_with_one_name_are_told_apart_and_a_removed_layer_leaves_the_selection(self):
        project = QgsProject.instance()
        root = project.layerTreeRoot()
        a = QgsVectorLayer("Point?crs=EPSG:4326", "Jordan ADM1", "memory")
        b = QgsVectorLayer("Point?crs=EPSG:4326", "Jordan ADM1", "memory")
        project.addMapLayer(a, False)
        project.addMapLayer(b, False)
        root.addGroup("Boundaries").addLayer(a)
        root.addGroup("Old").addLayer(b)
        self.dock.refresh_context_row()
        self.ct._layer_context_selection = {b.id(): False}
        self.dock.refresh_context_row()
        self.assertIn("Jordan ADM1 (Boundaries) · 1 layer", self.dock.context_row._text)
        self.assertEqual(self.dock.context_row.change.accessibleName(), "Change context layers")
        b_id = b.id()
        project.removeMapLayer(b_id)
        QApplication.processEvents()
        self.assertNotIn(b_id, self.ct._layer_context_selection)
        self.assertIn("1 layer", self.dock.context_row._text)

    def test_the_model_gets_only_the_layer_chosen_by_id(self):
        from unittest.mock import patch
        from cartogen_ai.core.agent.map_context import get_map_context_summary
        project = QgsProject.instance()
        a = QgsVectorLayer("Point?crs=EPSG:4326", "Jordan ADM1", "memory")
        b = QgsVectorLayer("Point?crs=EPSG:4326", "Jordan ADM1", "memory")
        project.addMapLayers([a, b])
        self.ct._layer_context_selection = {a.id(): False}
        captured = {}
        from cartogen_ai.core.services import task_runner
        real = task_runner.run_agent_task

        def spy(**kwargs):
            captured["map_context"] = kwargs.get("map_context")
            return real(**kwargs)
        self.agent.client.script = [{"message": {"role": "assistant", "content": "ok"}}]
        with patch("cartogen_ai.core.services.task_runner.run_agent_task", side_effect=spy):
            self.ct._dispatch_message("how many points", None)
            _pump(until=lambda: "map_context" in captured)
        self.assertEqual(len(get_map_context_summary()["layers"]), 2)
        self.assertEqual(len(captured["map_context"]["layers"]), 1)
        self.assertNotIn("id", captured["map_context"]["layers"][0])

    # ---- progress and stopped ----------------------------------------------------------------------------------------------------------
    def test_the_progress_card_counts_steps_and_turns_into_the_stopped_card(self):
        plan = {"title": "Importing boundaries", "tasks": [
            {"id": "1", "description": "download", "status": "DONE"}, {"id": "2", "description": "validate", "status": "DONE"},
            {"id": "3", "description": "load", "status": "IN_PROGRESS"}, {"id": "4", "description": "style", "status": "TODO"}]}
        self.ct._on_live_plan_updated(plan)
        text = self.ct.chat_browser.toPlainText()
        self.assertIn("Step 3 of 4", text)
        self.assertEqual(self.ct._last_announcement, "Step 3 of 4: load")
        self.ct._turn_stopped = True
        self.ct.presenter.render_plan_stopped()
        text = self.ct.chat_browser.toPlainText()
        self.assertIn("Done before you stopped", text)
        self.assertIn("Not done", text)
        self.assertEqual(self.ct._last_announcement, "Task stopped")

    # ---- conversation ----------------------------------------------------------------------------------------------------------------
    def test_scrolled_up_new_content_shows_new_messages_instead_of_moving(self):
        for i in range(60):
            self.ct.chat_browser.append(f"line {i}<br><br>")
        QApplication.processEvents()
        bar = self.ct.chat_browser.verticalScrollBar()
        self.assertIs(bar, self.ct.conversation.verticalScrollBar(), "the transcript scrolls with the conversation, cards included")
        self.ct._scroll_to_bottom()
        _pump(300)
        bar.setValue(0)
        self.ct._follow_bottom = False
        for i in range(20):
            self.ct.chat_browser.append(f"more {i}<br><br>")
        _pump(200)
        self.assertEqual(bar.value(), 0)
        self.assertTrue(self.ct.conversation.new_messages_btn.isVisible())
        QTest.mouseClick(self.ct.conversation.new_messages_btn, Qt.MouseButton.LeftButton)
        self.assertEqual(bar.value(), bar.maximum())


if __name__ == "__main__":
    unittest.main()
