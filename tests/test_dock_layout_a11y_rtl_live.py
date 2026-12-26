"""Phase 7d (UI-17, UI-18, UI-19), real QGIS (CI live job): the dock's four layout modes, the accessibility walk and tab order, and the
right-to-left chrome."""
import unittest

from tests.test_chat_widget_live import _boot_qgis, _FakeAgent, _pump

try:
    from qgis.core import QgsProject, QgsVectorLayer
    from qgis.PyQt.QtCore import QPoint, Qt
    from qgis.PyQt.QtTest import QTest
    from qgis.PyQt.QtWidgets import QApplication, QBoxLayout
    LIVE = True
except ImportError:
    LIVE = False


def _receipt(layer_id="", name="Jordan ADM1", **kw):
    base = {"tool": "load_vector_layer", "outcome": "succeeded", "action": "added_layer", "layer_id": layer_id, "layer_name": name,
            "qualifier": "", "feature_count": 3, "count_unit": "", "key_count": None, "geometry": "Point", "crs": "EPSG:4326", "source": "",
            "license": "", "output_path": "", "sha256": "", "size_bytes": None, "scope": {}, "warnings": [], "error": "", "done_so_far": [],
            "storage": "memory", "checks": {"reopened_ok": True, "project_saved": False}}
    base.update(kw)
    return base


@unittest.skipUnless(LIVE, "requires real QGIS")
class TestDockLayoutA11yRtl(unittest.TestCase):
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

    def _dock(self, width=480):
        dock = self.DockCls(agent_provider=lambda: self.agent)
        dock.resize(width, 700)
        dock.show()
        self.addCleanup(dock.close)
        QApplication.processEvents()
        return dock

    def _resize(self, dock, width):
        dock.resize(width, 700)
        _pump(60)

    def _gate(self, dock, tool="export_layer", args=None):
        tm = self.agent.task_manager
        tm.create_plan("Export", ["Export the layer"])
        task = tm.tasks[-1]
        tm.set_task_preview(task["id"], code_snippet="", rationale="Writes the file.", is_destructive=True)
        task["pending_tool"], task["pending_args"] = tool, args or {"layer_name": "Jordan ADM1", "output_path": "C:/out/Jordan_ADM1.gpkg"}
        dock.chat_tab_widget._show_safety_gate_in_chat(self.agent)
        return dock.chat_tab_widget.gate_cards.open_cards()[str(task["id"])]

    # ---- UI-17 responsive ------------------------------------------------------------------------------------------------------------
    def test_narrow_folds_result_buttons_into_more_and_stacks_card_rows(self):
        dock = self._dock(480)
        card = dock.chat_tab_widget.result_cards.show_receipts([_receipt()])[0]
        gate = self._gate(dock)
        _pump(30)
        self.assertEqual(dock._layout_mode, "regular")
        self.assertFalse(card.button_row.more.isVisibleTo(card))
        self.assertTrue(card.buttons["Print map"].isVisibleTo(card))
        self._resize(dock, 320)
        self.assertEqual(dock._layout_mode, "narrow")
        self.assertTrue(card.button_row.more.isVisibleTo(card), "Narrow: the primary button plus More")
        self.assertFalse(card.buttons["Details"].isVisibleTo(card))
        self.assertTrue(card.buttons["Zoom to layer"].isVisibleTo(card))
        self.assertEqual([a.text() for a in card.button_row.menu.actions()], ["Details", "Print map"])
        self.assertEqual(card.button_row.more.accessibleName(), "More actions")
        self.assertTrue(all(r.direction() == QBoxLayout.Direction.TopToBottom for r in gate.row_layouts), "Narrow: labels above values")
        self.assertTrue(gate.cancel.isVisibleTo(gate), "Cancel is never behind a menu")
        self._resize(dock, 520)
        self.assertFalse(card.button_row.more.isVisibleTo(card))
        self.assertTrue(all(r.direction() == QBoxLayout.Direction.LeftToRight for r in gate.row_layouts))

    def test_the_more_menu_runs_the_same_action(self):
        dock = self._dock(320)
        card = dock.chat_tab_widget.result_cards.show_receipts([_receipt(name="Buffers")])[0]
        _pump(30)
        next(a for a in card.button_row.menu.actions() if a.text() == "Print map").trigger()
        self.assertEqual(dock.chat_tab_widget.input_edit.toPlainText(), "Make a print map of Buffers")

    def test_a_card_under_the_welcome_block_at_320_px_settles(self):
        """Found in this phase: at 320 px a result card under the welcome block made the scroll bar come and go, the block refitted on its
        own width each time (hints off, bar gone, wider, hints on, bar back) and QGIS crashed. The block now fits to a width that allows
        for the bar."""
        dock = self._dock(320)
        dock.chat_tab_widget.result_cards.show_receipts([_receipt()])
        welcome = dock.chat_tab_widget._welcome
        _pump(200)
        first = (welcome.width(), welcome.height())
        _pump(200)
        self.assertEqual((welcome.width(), welcome.height()), first)

    def test_compact_folds_only_when_the_buttons_would_wrap(self):
        dock = self._dock(400)
        card = dock.chat_tab_widget.result_cards.show_receipts([_receipt()])[0]
        _pump(60)
        self.assertEqual(dock._layout_mode, "compact")
        conversation = dock.chat_tab_widget.conversation
        available = conversation._card_width() - 25
        self.assertEqual(card.button_row.collapsed, card.button_row.needed_width() > available)

    def test_wide_caps_messages_and_cards_at_720(self):
        dock = self._dock(1000)
        _pump(60)
        self.assertEqual(dock._layout_mode, "wide")
        conversation = dock.chat_tab_widget.conversation
        card = dock.chat_tab_widget.result_cards.show_receipts([_receipt()])[0]
        _pump(60)
        self.assertLessEqual(card.width(), 720)
        self.assertLessEqual(conversation.transcript.width(), 720 + 28)
        self.assertGreater(conversation.viewport().width(), 720 + 28)
        self.assertEqual(conversation.transcript.mapTo(conversation.viewport(), QPoint(0, 0)).x(), 0, "at the leading edge")
        self._resize(dock, 600)
        self.assertEqual(conversation.trailing_space(), 0)
        self.assertGreater(conversation.transcript.width(), 500)

    def test_the_context_row_names_one_layer_in_narrow_mode(self):
        for name in ("Roads", "Sites", "Wells"):
            layer = QgsVectorLayer("Point?crs=EPSG:4326", name, "memory")
            QgsProject.instance().addMapLayer(layer)
        dock = self._dock(480)
        ids = [layer.id() for layer in QgsProject.instance().mapLayers().values()]
        dock.chat_tab_widget._layer_context_selection = dict.fromkeys(ids, True)
        dock.refresh_context_row()
        self.assertIn("+1 · 3 layers", dock.context_row._text)
        self._resize(dock, 320)
        self.assertIn("+2 · 3 layers", dock.context_row._text)

    # ---- UI-18 accessibility ---------------------------------------------------------------------------------------------------------
    def test_no_focusable_control_is_unnamed_in_any_mode(self):
        from cartogen_ai.core.ui.accessibility import unnamed_focusable
        dock = self._dock(480)
        dock.chat_tab_widget.result_cards.show_receipts([_receipt()])
        self._gate(dock)
        for width in (320, 360, 480, 900):
            self._resize(dock, width)
            names = [(type(w).__name__, w.objectName()) for w in unnamed_focusable(dock)]
            self.assertEqual(names, [], f"unnamed controls at {width} px")

    def test_tab_order_follows_the_spec_and_shift_tab_reverses_it(self):
        dock = self._dock(480)
        card = dock.chat_tab_widget.result_cards.show_receipts([_receipt()])[0]
        _pump(30)
        dock.activateWindow()
        header, composer = dock.header, dock.chat_tab_widget.composer
        header.provider_chip.setFocus()
        _pump(20)
        seen = [QApplication.focusWidget()]
        for _ in range(24):
            QTest.keyClick(QApplication.focusWidget(), Qt.Key.Key_Tab)
            seen.append(QApplication.focusWidget())
            if seen[-1] is composer.layer_context_btn:
                break
        expected_start = [header.provider_chip, header.status_btn, header.history_btn, header.settings_btn, dock.context_row.change]
        self.assertEqual(seen[:5], expected_start, [type(w).__name__ + ":" + w.accessibleName() for w in seen])
        self.assertLess(seen.index(card.heading), seen.index(composer.input_edit), "cards come before the text box")
        self.assertLess(seen.index(card.buttons["Zoom to layer"]), seen.index(card.buttons["Details"]))
        at = seen.index(composer.input_edit)
        self.assertEqual(seen[at + 1], composer.attach_btn)
        self.assertEqual(seen[at + 2], composer.layer_context_btn)
        QTest.keyClick(QApplication.focusWidget(), Qt.Key.Key_Backtab)
        back = QApplication.focusWidget()
        self.assertIs(back, seen[-2])

    def test_focus_returns_to_the_text_box_when_a_focused_card_closes(self):
        dock = self._dock(480)
        gate = self._gate(dock)
        dock.activateWindow()
        gate.cancel.setFocus()
        _pump(30)
        QTest.mouseClick(gate.cancel, Qt.MouseButton.LeftButton)
        _pump(30)
        self.assertIs(QApplication.focusWidget(), dock.chat_tab_widget.input_edit)

    # ---- UI-19 right-to-left ---------------------------------------------------------------------------------------------------------
    def test_right_to_left_chrome_mirrors_and_keeps_file_names_in_order(self):
        QApplication.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.addCleanup(QApplication.setLayoutDirection, Qt.LayoutDirection.LeftToRight)
        dock = self._dock(480)
        _pump(30)

        def x(widget):
            return widget.mapTo(dock, QPoint(0, 0)).x()
        header, composer = dock.header, dock.chat_tab_widget.composer
        self.assertGreater(x(header.mark), x(header.history_btn), "the mark sits on the right, History and Settings on the left")
        self.assertLess(x(composer.run_button), x(composer.attach_btn), "Send sits on the left of the composer, Attach on the right")
        gate = self._gate(dock)
        self.assertIn("border-right:", gate.styleSheet().replace(" ", ""))
        file_text = next(text.text() for name, text in gate.row_labels if name.text() == "File")
        self.assertIn("\u2066", file_text)
        card = dock.chat_tab_widget.result_cards.show_receipts([_receipt()])[0]
        self.assertIn("border-right:", card.styleSheet().replace(" ", ""))
        self.assertIn("\u2066EPSG:4326\u2069", " ".join(label.text() for _k, label in card.line_labels))

    def test_an_arabic_message_keeps_its_file_name_in_order_and_english_has_no_isolates(self):
        dock = self._dock(480)
        ct = dock.chat_tab_widget
        ct._add_message("ai", "تم حفظ الطبقة في الملف Jordan_ADM1.gpkg")
        ct._add_message("ai", "Saved the layer to Jordan_ADM1.gpkg")
        text = ct.chat_browser.toPlainText()
        self.assertIn("\u2066Jordan_ADM1.gpkg\u2069", text)
        self.assertEqual(text.count("\u2066"), 1)


if __name__ == "__main__":
    unittest.main()
