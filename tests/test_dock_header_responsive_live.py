"""The dock header (phase 7, UI-04, UI-05, UI-17), real QGIS (CI live job).

rc14 live run (2026-12-15, rows G7, G8, V2): the header set the dock's minimum width to 605 px, so on a smaller screen Settings sat off the
screen. The rebuilt header is two rows: the mark, the name, History and Settings; then the provider chip and the data-location status. The dock
works from 320 px, the provider name is never cut (only the model is elided), and switching provider posts no chat message."""
import unittest

from tests.test_chat_widget_live import _boot_qgis, _FakeAgent

try:
    from qgis.PyQt.QtWidgets import QApplication
    from qgis.core import QgsSettings
    LIVE = True
except ImportError:
    LIVE = False


@unittest.skipUnless(LIVE, "requires real QGIS")
class TestDockHeader(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _boot_qgis()
        from cartogen_ai.core.ui.dock_widget import CartogenAiDockWidget
        cls.DockCls = CartogenAiDockWidget

    def setUp(self):
        from cartogen_ai.core.agent.chat_persistence import clear_saved_chat_history
        clear_saved_chat_history()
        settings = QgsSettings()
        saved = {k: settings.value(k) for k in ("cartogen_ai/provider", "cartogen_ai/ollama_model", "cartogen_ai/egress_gate_mode")}

        def restore():
            for k, v in saved.items():
                settings.setValue(k, v) if v is not None else settings.remove(k)
        self.addCleanup(restore)
        settings.setValue("cartogen_ai/provider", "ollama")
        settings.setValue("cartogen_ai/ollama_model", "llama3.1-a-very-long-model-name-that-will-not-fit:70b-instruct")
        self.agent = _FakeAgent(script=[])
        self.agent.client.base_url = "http://localhost:11434/v1/chat/completions"
        self.agent.client.model = "llama3.1-a-very-long-model-name-that-will-not-fit:70b-instruct"
        self.dock = self.DockCls(agent_provider=lambda: self.agent)
        self.dock.show()
        self.addCleanup(self.dock.close)
        QApplication.processEvents()

    def _buttons(self):
        h = self.dock.header
        return (h.history_btn, h.settings_btn, h.provider_chip, h.status_btn)

    def test_the_dock_works_from_320_px(self):
        self.assertLessEqual(self.dock.widget().minimumSizeHint().width(), 330)
        self.dock.resize(320, 600)
        QApplication.processEvents()
        width = self.dock.width()
        for button in self._buttons():
            right = button.mapTo(self.dock, button.rect().topRight()).x()
            self.assertLessEqual(right, width, f"{button.accessibleName()} sticks out of the dock ({right} > {width})")
            self.assertTrue(button.isVisible(), button.accessibleName())

    def test_the_provider_name_is_never_cut_only_the_model(self):
        for width in (320, 360, 480):
            self.dock.resize(width, 600)
            QApplication.processEvents()
            text = self.dock.header.provider_chip.text()
            self.assertTrue(text.startswith("Ollama"), (width, text))
        self.dock.resize(320, 600)
        QApplication.processEvents()
        self.assertNotIn("70b-instruct-and", self.dock.header.provider_chip.text())
        self.assertIn("llama3.1", self.dock.header.provider_chip.toolTip())
        self.assertIn("localhost", self.dock.header.provider_chip.toolTip())

    def test_a_local_endpoint_reads_local_only_and_a_cloud_one_follows_the_gate_mode(self):
        h = self.dock.header
        self.assertEqual(h.status_btn.accessibleName(), "Data location: Local only")
        self.agent.client.base_url = "https://openrouter.ai/api/v1"
        settings = QgsSettings()
        for mode, text in (("enforce", "Cloud · protected layers blocked"), ("warn", "Cloud · asks before protected layers"),
                           ("off", "Cloud · no layer protection"), ("not-a-mode", "Cloud · protected layers blocked")):
            settings.setValue("cartogen_ai/egress_gate_mode", mode)
            self.dock._refresh_header(self.agent)
            self.assertEqual(h.status_btn.accessibleName(), "Data location: " + text, mode)

    def test_narrow_mode_hides_the_name_and_shortens_the_status(self):
        self.dock.resize(320, 600)
        QApplication.processEvents()
        self.assertFalse(self.dock.header.name_label.isVisible())
        self.assertEqual(self.dock.header.status_btn.text(), "Local")
        self.dock.resize(600, 600)
        QApplication.processEvents()
        self.assertTrue(self.dock.header.name_label.isVisible())
        self.assertEqual(self.dock.header.status_btn.text(), "Local only")

    def test_history_and_settings_menus_hold_what_moved_out_of_the_header_and_composer(self):
        h = self.dock.header
        self.assertEqual(h.history_btn.accessibleName(), "Conversation history")
        self.assertEqual(h.settings_btn.accessibleName(), "Cartogen settings")
        self.assertEqual([a.text() for a in h.history_btn.menu().actions()], ["New chat", "Clear saved chat for this project…"])
        settings_menu = [a.text() for a in h.settings_btn.menu().actions() if not a.isSeparator()]
        self.assertEqual(settings_menu, ["Memory", "Privacy (layer sensitivity)", "Connections", "Settings", "Help"])

    def test_switching_provider_posts_no_chat_message_and_waits_for_a_running_task(self):
        ct = self.dock.chat_tab_widget
        before = ct.chat_browser.toPlainText()
        ct.send_btn.setEnabled(False)
        ct.stop_btn.setEnabled(True)                       # a task is running
        self.dock._on_provider_switch("openrouter")
        self.assertEqual(QgsSettings().value("cartogen_ai/provider"), "ollama", "the switch waits for the task")
        self.assertEqual(self.dock.header.provider_chip.text(), "Switch after this task")
        ct.stop_btn.setEnabled(False)
        ct.send_btn.setEnabled(True)                       # the task ended
        self.assertEqual(QgsSettings().value("cartogen_ai/provider"), "openrouter")
        self.assertEqual(ct.chat_browser.toPlainText(), before, "the chip shows the change; no chat message")

    def test_no_emoji_in_the_header(self):
        h = self.dock.header
        for text in (h.name_label.text(), h.provider_chip.text(), h.status_btn.text()):
            self.assertFalse(any(ord(c) > 0x2BFF for c in text), text)


if __name__ == "__main__":
    unittest.main()
