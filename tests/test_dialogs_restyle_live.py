"""Phase 7e (owner choices Dec 26: "Restyle all four", then "match the current UI design, simplify, unify the UI elements"), real QGIS
(CI live job): the Settings, Connections, Memory and Layer sensitivity windows are built from the same parts as the panel (its header,
cards, closed groups and a footer) with its design tokens. Settings no longer scrolls sideways, Memory shows no undrawable character and
keeps its four data buttons in two columns, and Layer sensitivity lists every layer with its protection."""
import unittest
from unittest.mock import patch

from tests.test_chat_widget_live import _boot_qgis, _FakeAgent, _pump

try:
    from qgis.core import QgsProject, QgsVectorLayer
    from qgis.PyQt.QtWidgets import QLabel, QMessageBox
    LIVE = True
except ImportError:
    LIVE = False


@unittest.skipUnless(LIVE, "requires real QGIS")
class TestDialogsRestyle(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _boot_qgis()

    def setUp(self):
        QgsProject.instance().removeAllMapLayers()
        self.addCleanup(QgsProject.instance().removeAllMapLayers)

    def _show(self, dialog, width, height):
        self.addCleanup(dialog.close)
        dialog.resize(width, height)
        dialog.show()
        _pump(150)
        return dialog

    def _settings(self, width=560):
        from cartogen_ai.core.ui.settings_dialog import CartogenAiSettingsDialog
        return self._show(CartogenAiSettingsDialog(), width, 700)

    def _connections(self):
        from cartogen_ai.core.ui.connections_dialog import CartogenAiConnectionsDialog
        return self._show(CartogenAiConnectionsDialog(), 700, 700)

    def _memory(self):
        from cartogen_ai.core.ui.dock_widget import CartogenAiDockWidget
        from cartogen_ai.core.ui.memory_dialog import CartogenAiMemoryDialog
        agent = _FakeAgent(script=[])
        dock = CartogenAiDockWidget(agent_provider=lambda: agent)
        self.addCleanup(dock.close)
        return self._show(CartogenAiMemoryDialog(dock), 460, 540), agent

    def _sensitivity(self):
        from cartogen_ai.core.ui.layer_sensitivity_dialog import LayerSensitivityDialog
        return self._show(LayerSensitivityDialog(), 480, 520)

    def test_all_four_windows_use_the_panel_tokens_and_no_inline_grey(self):
        memory, _agent = self._memory()
        for dialog in (self._settings(), self._connections(), memory, self._sensitivity()):
            tokens = dialog._tokens
            sheet = dialog.styleSheet()
            self.assertIn(tokens["primary_fill"], sheet, type(dialog).__name__)
            self.assertIn(tokens["muted"], sheet)
            self.assertNotIn("#a3255a", sheet)
            grey = [label.text()[:40] for label in dialog.findChildren(QLabel) if "color: gray" in label.styleSheet()]
            self.assertEqual(grey, [], type(dialog).__name__)

    def test_links_in_the_connections_window_are_the_panel_teal(self):
        dialog = self._connections()
        links = [label.text() for label in dialog.findChildren(QLabel) if "<a " in label.text()]
        self.assertTrue(links)
        self.assertTrue(all(f'color: {dialog._tokens["teal"]};' in text for text in links))

    def test_settings_does_not_scroll_sideways_at_its_narrow_widths(self):
        for width in (520, 560, 620):
            dialog = self._settings(width)
            area = dialog._scroll_area
            self.assertFalse(area.horizontalScrollBar().isVisible(), width)
            self.assertLessEqual(area.widget().minimumSizeHint().width(), area.viewport().width(), width)

    def test_every_window_is_header_cards_and_footer(self):
        from qgis.PyQt.QtWidgets import QFrame, QWidget
        from cartogen_ai.core.ui.dialog_style import WindowHeader
        memory, _agent = self._memory()
        expected = {"CartogenAiSettingsDialog": 5, "CartogenAiConnectionsDialog": 1, "CartogenAiMemoryDialog": 3, "LayerSensitivityDialog": 2}
        for dialog in (self._settings(), self._connections(), memory, self._sensitivity()):
            name = type(dialog).__name__
            self.assertEqual(len(dialog.findChildren(WindowHeader)), 1, name)
            self.assertEqual(len([f for f in dialog.findChildren(QFrame) if f.objectName() == "windowCard"]), expected[name], name)
            self.assertEqual(len([w for w in dialog.findChildren(QWidget) if w.objectName() == "windowFooter"]), 1, name)

    def test_settings_sections_are_cards_in_the_agreed_order_and_the_long_privacy_text_is_closed(self):
        from qgis.PyQt.QtWidgets import QFrame
        dialog = self._settings()
        cards = [f for f in dialog.findChildren(QFrame) if f.objectName() == "windowCard"]
        self.assertEqual([c.accessibleName() for c in sorted(cards, key=lambda c: c.property("section"))],
                         ["Privacy and data protection", "How the assistant works", "Who the assistant writes for", "Print layouts", "Diagnostics"])
        self.assertTrue(dialog.privacy_about.body.isHidden())
        self.assertIn("Connection in use:", dialog.connection_summary_label.text())

    def test_memory_shows_no_undrawable_character_and_its_data_buttons_sit_in_two_rows(self):
        dialog, agent = self._memory()
        agent.memory_manager.store_project_note("preferred_crs", "EPSG:32638")
        dialog.refresh()
        text = dialog.memory_browser.toPlainText()
        self.assertIn("EPSG:32638", text)
        self.assertFalse(any(ord(ch) > 0xFFFF for ch in text))
        from qgis.PyQt.QtCore import QPoint

        def y(widget):
            return widget.mapTo(dialog, QPoint(0, 0)).y()
        rows = {y(dialog.export_data_btn), y(dialog.clear_saved_chat_btn), y(dialog.clear_memory_btn), y(dialog.clear_global_memory_btn)}
        self.assertEqual(len(rows), 2)
        self.assertLess(y(dialog.memory_browser), y(dialog.export_data_btn), "the notes come first, the data buttons below them")
        self.assertTrue(dialog.storage_label.text(), "where the notes are kept is said under the title")

    def test_sensitivity_lists_every_layer_with_its_protection_and_a_row_picks_the_layer(self):
        for name in ("zones", "clinics"):
            QgsProject.instance().addMapLayer(QgsVectorLayer("Point?crs=EPSG:4326", name, "memory"))
        dialog = self._sensitivity()
        table = dialog.layer_table
        self.assertEqual([table.item(r, 0).text() for r in range(table.rowCount())], ["clinics", "zones"])
        self.assertEqual([table.item(r, 1).text() for r in range(table.rowCount())], ["untagged", "untagged"])
        table.selectRow(1)
        self.assertEqual(dialog.layer_combo.currentText(), "zones")
        dialog.level_combo.setCurrentIndex(dialog.level_combo.findText("RESTRICTED"))
        with patch("cartogen_ai.core.ui.layer_sensitivity_dialog.QMessageBox.question", return_value=QMessageBox.StandardButton.Yes):
            dialog._apply_clicked()
        self.assertEqual(table.item(1, 1).text(), "RESTRICTED")
        self.assertEqual(table.item(0, 1).text(), "untagged")
        self.assertTrue(table.accessibleName())


if __name__ == "__main__":
    unittest.main()
