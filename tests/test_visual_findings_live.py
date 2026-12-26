"""Phase 6 of the 1.20.1 task list (PLAN-122), live QGIS: the real panel. Every control has an accessible name (V6), the provider selector's
tooltip names the model (V1), the input box grows with its text and shortens its hint on a narrow panel (V2), and an Arabic reply is laid out
right to left (V10). CI-only: the Docker QGIS run is the execution evidence."""
import unittest

try:
    from qgis.core import QgsSettings
    from qgis.PyQt.QtWidgets import QAbstractButton, QComboBox, QLineEdit, QTextEdit
    QGIS_LIVE_AVAILABLE = True
except ImportError:
    QGIS_LIVE_AVAILABLE = False


@unittest.skipUnless(QGIS_LIVE_AVAILABLE, "needs real qgis.core/qgis.PyQt bindings")
class TestVisualFindingsLive(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from tests.test_chat_widget_live import _boot_qgis
        _boot_qgis()

    def _dock(self):
        from cartogen_ai.core.agent.chat_persistence import clear_saved_chat_history
        from cartogen_ai.core.ui.dock_widget import CartogenAiDockWidget
        from tests.test_chat_widget_live import _FakeAgent
        clear_saved_chat_history()
        dock = CartogenAiDockWidget(agent_provider=lambda: _FakeAgent(script=[]))
        dock.show()
        self.addCleanup(dock.close)
        return dock

    def test_every_visible_control_has_an_accessible_name(self):
        dock = self._dock()
        dock.resize(320, 700)          # narrow: the header buttons lose their labels
        unnamed = [type(w).__name__ + ":" + w.objectName() for w in dock.findChildren((QAbstractButton, QComboBox, QLineEdit, QTextEdit))
                   if w.isVisible() and not w.accessibleName()]
        self.assertEqual(unnamed, [])
        self.assertTrue(dock.settings_btn.accessibleName())

    def test_provider_tooltip_names_the_model(self):
        dock = self._dock()
        key = dock.provider_model_key(dock.provider_combo.currentData())
        settings = QgsSettings()
        saved = settings.value(key)
        self.addCleanup(lambda: settings.setValue(key, saved) if saved is not None else settings.remove(key))
        settings.setValue(key, "test-model-7b")
        dock._refresh_provider_tooltip()
        self.assertIn("test-model-7b", dock.provider_combo.toolTip())
        self.assertIn(dock.provider_combo.currentText(), dock.provider_combo.accessibleDescription())

    def test_input_grows_with_text_and_the_hint_shortens_when_narrow(self):
        dock = self._dock()
        box = dock.chat_tab_widget.input_edit
        start = box.height()
        box.setPlainText("\n".join(f"line {i}" for i in range(12)))
        self.assertGreater(box.height(), start)
        self.assertLessEqual(box.height(), box.MAX_HEIGHT)
        box.resize(300, box.height())
        box.setPlaceholderText(box.long_hint())
        self.assertEqual(box.placeholderText(), box.short_hint())
        box.resize(600, box.height())
        box.setPlaceholderText(box.long_hint())
        self.assertEqual(box.placeholderText(), box.long_hint())

    def test_an_arabic_reply_is_laid_out_right_to_left(self):
        dock = self._dock()
        ct = dock.chat_tab_widget
        ct._add_message("ai", "تمت إضافة الطبقة بنجاح إلى المشروع")
        self.assertIn('dir="rtl"', ct.chat_browser.toHtml().replace("'", '"') + "".join(getattr(ct, "_messages_html", []) or []))


if __name__ == "__main__":
    unittest.main()
