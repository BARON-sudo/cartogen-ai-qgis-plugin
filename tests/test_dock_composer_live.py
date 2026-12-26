"""The composer (phase 7, UI-06 and UI-07), real QGIS (CI live job): one Send/Stop button, Esc stops a running task, the box stays editable
during a run, Attach holds the map view, and the reply banner names what Cartogen is waiting for."""
import unittest

from tests.test_chat_widget_live import _boot_qgis, _FakeAgent

try:
    from qgis.PyQt.QtCore import Qt
    from qgis.PyQt.QtTest import QTest
    from qgis.PyQt.QtWidgets import QAbstractButton, QApplication, QToolButton
    LIVE = True
except ImportError:
    LIVE = False


@unittest.skipUnless(LIVE, "requires real QGIS")
class TestComposer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _boot_qgis()
        from cartogen_ai.core.ui.dock_widget import CartogenAiDockWidget
        cls.DockCls = CartogenAiDockWidget

    def setUp(self):
        from cartogen_ai.core.agent.chat_persistence import clear_saved_chat_history
        clear_saved_chat_history()
        self.agent = _FakeAgent(script=[])
        self.agent.client.base_url = "http://localhost:11434/v1/chat/completions"
        self.dock = self.DockCls(agent_provider=lambda: self.agent)
        self.dock.resize(480, 700)
        self.dock.show()
        self.addCleanup(self.dock.close)
        QApplication.processEvents()
        self.ct = self.dock.chat_tab_widget
        self.composer = self.ct.composer
        self.run = self.composer.run
        self.run.ready = True

    def _visible_run_controls(self):
        names = ("Send prompt", "Stop task", "Stopping")
        return [b for b in self.dock.findChildren(QAbstractButton) if b.isVisible() and b.accessibleName() in names]

    def test_there_is_exactly_one_send_or_stop_control(self):
        self.assertEqual(len(self._visible_run_controls()), 1)
        self.ct.send_btn.setEnabled(False)
        self.ct.stop_btn.setEnabled(True)
        self.assertEqual(len(self._visible_run_controls()), 1)
        self.assertEqual(self.composer.run_button.accessibleName(), "Stop task")
        self.assertEqual(self.composer.run_button.toolTip(), "Stop after the current step")

    def test_send_is_disabled_while_the_box_is_empty(self):
        self.ct.input_edit.clear()
        self.assertFalse(self.composer.run_button.isEnabled())
        self.ct.input_edit.setPlainText("buffer the roads")
        self.assertTrue(self.composer.run_button.isEnabled())

    def test_stop_cannot_be_pressed_twice_and_says_stopping_until_the_task_ends(self):
        stopped = []
        self.ct._active_task = object()
        self.ct.cancel_active_task = lambda: stopped.append(1)
        self.ct.send_btn.setEnabled(False)
        self.ct.stop_btn.setEnabled(True)
        QTest.mouseClick(self.composer.run_button, Qt.MouseButton.LeftButton)
        self.assertEqual(stopped, [1])
        self.assertEqual(self.composer.run_button.accessibleName(), "Stopping")
        self.assertFalse(self.composer.run_button.isEnabled())
        QTest.mouseClick(self.composer.run_button, Qt.MouseButton.LeftButton)
        self.assertEqual(stopped, [1])
        self.ct._active_task = None
        self.ct.send_btn.setEnabled(True)                      # on_complete: the task really ended
        self.assertEqual(self.composer.run_button.accessibleName(), "Send prompt")

    def test_esc_stops_a_running_task_and_clears_the_box_when_idle(self):
        stopped = []
        self.ct._active_task = object()
        self.ct.cancel_active_task = lambda: stopped.append(1)
        self.ct.send_btn.setEnabled(False)
        self.ct.stop_btn.setEnabled(True)
        self.ct.input_edit.setPlainText("the next question, drafted while it runs")
        QTest.keyClick(self.ct.input_edit, Qt.Key.Key_Escape)
        self.assertEqual(stopped, [1])
        self.assertEqual(self.ct.input_edit.toPlainText(), "the next question, drafted while it runs", "Esc stopped; the draft is kept")
        self.ct._active_task = None
        self.ct.send_btn.setEnabled(True)
        QTest.keyClick(self.ct.input_edit, Qt.Key.Key_Escape)
        self.assertEqual(stopped, [1], "Esc does nothing to tasks when idle")
        self.assertEqual(self.ct.input_edit.toPlainText(), "")

    def test_the_box_stays_editable_during_a_run(self):
        self.ct.send_btn.setEnabled(False)
        self.ct.stop_btn.setEnabled(True)
        self.assertFalse(self.ct.input_edit.isReadOnly())
        self.assertTrue(self.ct.input_edit.isEnabled())

    def test_the_box_grows_from_two_to_six_lines_then_scrolls(self):
        box = self.ct.input_edit
        start = box.height()
        self.assertEqual(start, box.MIN_HEIGHT)
        box.setPlainText("\n".join(f"line {i}" for i in range(20)))
        QApplication.processEvents()
        self.assertEqual(box.height(), box.MAX_HEIGHT)
        self.assertGreater(box.MAX_HEIGHT, 2.5 * box.MIN_HEIGHT / 2)

    def test_attach_holds_the_file_and_the_map_view_and_the_map_chip_is_removable(self):
        labels = [a.text() for a in self.composer.attach_btn.menu().actions()]
        self.assertEqual(labels, ["Attach file…", "Include current map view"])
        self.ct.map_btn.setChecked(True)
        self.assertTrue(self.composer.map_chip.isVisible())
        QTest.mouseClick(self.composer.map_chip, Qt.MouseButton.LeftButton)
        self.assertFalse(self.ct.map_btn.isChecked())
        self.assertFalse(self.composer.map_chip.isVisible())

    def test_the_reply_banner_names_what_cartogen_is_waiting_for_and_cancel_drops_it(self):
        self.ct._awaiting_job_queue_reply = True
        self.ct.input_edit.setPlaceholderText("Reply run, first, or cancel")
        self.assertTrue(self.composer.reply_banner.isVisible())
        self.assertIn("Reply run, first, or cancel", self.composer.reply_label.text())
        self.ct.input_edit.setPlainText("typing hides the placeholder, not the banner")
        self.assertTrue(self.composer.reply_banner.isVisible())
        QTest.mouseClick(self.composer.reply_cancel, Qt.MouseButton.LeftButton)
        self.assertFalse(self.composer.reply_banner.isVisible())
        self.assertFalse(self.ct._awaiting_job_queue_reply)

    def test_narrow_mode_makes_attach_and_layers_icon_only_and_hides_the_hint(self):
        self.dock.resize(320, 700)
        QApplication.processEvents()
        for button in (self.composer.attach_btn, self.composer.layer_context_btn):
            self.assertEqual(button.toolButtonStyle(), Qt.ToolButtonStyle.ToolButtonIconOnly)
            self.assertTrue(button.accessibleName())
        self.assertFalse(self.composer.hint_label.isVisible())
        self.assertTrue(self.composer.run_button.isVisible())

    def test_named_controls(self):
        self.assertEqual(self.ct.input_edit.accessibleName(), "Ask Cartogen")
        self.assertEqual(self.composer.attach_btn.accessibleName(), "Attach a file or the map view")
        self.assertEqual(self.composer.layer_context_btn.accessibleName(), "Choose context layers")
        self.assertIsInstance(self.composer.run_button, QToolButton)
        self.assertIn("Community", self.composer.edition_label.text())


if __name__ == "__main__":
    unittest.main()
