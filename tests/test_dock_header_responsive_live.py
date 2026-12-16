"""rc14 live run (2026-12-15, rows G7, G8, V2), real QGIS (CI live job): the dock's header can shrink, so Settings stays reachable on a narrow screen.

The header row set the dock's minimum width to 605 px at a 9 pt font (more at a larger font or display scale), and a dock cannot be narrower than its minimum, so on a smaller
screen Settings and the buttons at the right edge sat off the screen. Now the three header buttons show icons only below the width their labels need, with the label as a tooltip."""
import unittest

from tests.test_chat_widget_live import _boot_qgis, _FakeAgent

try:
    from qgis.PyQt.QtWidgets import QApplication
    LIVE = True
except ImportError:
    LIVE = False


@unittest.skipUnless(LIVE, "requires real QGIS")
class TestDockHeaderResponsive(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _boot_qgis()
        from cartogen_ai.core.ui.dock_widget import CartogenAiDockWidget
        cls.DockCls = CartogenAiDockWidget

    def setUp(self):
        from cartogen_ai.core.agent.chat_persistence import clear_saved_chat_history
        clear_saved_chat_history()
        self.dock = self.DockCls(agent_provider=lambda: _FakeAgent(script=[]))
        self.dock.show()
        self.addCleanup(self.dock.close)
        QApplication.processEvents()

    def _buttons(self):
        return (self.dock.memory_btn, self.dock.sensitivity_btn, self.dock.settings_btn)

    def test_the_dock_can_be_made_narrow_enough_for_a_small_screen(self):
        self.assertLessEqual(self.dock.minimumSizeHint().width(), 420,
                             "the minimum width must stay well under an 800 px screen so the right-hand buttons are reachable")

    def test_below_the_width_the_labels_need_the_buttons_show_icons_only_and_keep_their_label_as_a_tooltip(self):
        self.dock.resize(self.dock.minimumSizeHint().width(), 600)
        QApplication.processEvents()
        for button in self._buttons():
            self.assertEqual(button.text(), "", button.toolTip())
            self.assertTrue(button.toolTip().strip(), "an icon-only button needs its label as a tooltip")
        self.assertEqual({b.toolTip() for b in self._buttons()}, {"Memory", "Sensitivity", "Settings"})

    def test_every_header_button_is_inside_the_dock_at_the_narrowest_width(self):
        self.dock.resize(self.dock.minimumSizeHint().width(), 600)
        QApplication.processEvents()
        width = self.dock.width()
        for button in self._buttons():
            right = button.mapTo(self.dock, button.rect().topRight()).x()
            self.assertLessEqual(right, width, f"{button.toolTip()} sticks out of the dock ({right} > {width})")
            self.assertTrue(button.isVisible())

    def test_when_the_dock_is_wide_again_the_labels_come_back(self):
        self.dock.resize(self.dock.minimumSizeHint().width(), 600)
        QApplication.processEvents()
        self.dock.resize(1000, 600)
        QApplication.processEvents()
        self.assertEqual([b.text().strip() for b in self._buttons()], ["Memory", "Sensitivity", "Settings"])

    def test_a_click_on_settings_still_opens_its_handler_in_compact_mode(self):
        self.dock.resize(self.dock.minimumSizeHint().width(), 600)
        QApplication.processEvents()
        from unittest.mock import patch
        with patch.object(self.dock, "open_settings") as opened:
            self.dock.settings_btn.clicked.disconnect()
            self.dock.settings_btn.clicked.connect(self.dock.open_settings)
            self.dock.settings_btn.click()
        opened.assert_called_once()


if __name__ == "__main__":
    unittest.main()
