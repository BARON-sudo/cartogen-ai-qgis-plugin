"""R06 (owner decision 2026-12-26), real QGIS in the CI live job: there is no question on first use; the Settings option "Save the conversation in
the project file" is the control. Turning it off and pressing OK shows a warning first; Yes deletes the chat the open project holds and turns
saving off, No keeps both and leaves the dialog open. With nothing saved there is no warning. The saved .qgz is read back after Yes."""
import os
import shutil
import tempfile
import unittest
import zipfile
from unittest.mock import patch

from tests.test_network_units_live import QGIS_LIVE_AVAILABLE, _boot

if QGIS_LIVE_AVAILABLE:
    from qgis.core import QgsProject, QgsSettings
    from qgis.PyQt.QtWidgets import QMessageBox

_MARK = "Mafraq survey team question R06 off"


def _qgs_text(path):
    with zipfile.ZipFile(path) as z:
        return "".join(z.read(n).decode("utf-8", "replace") for n in z.namelist() if n.endswith(".qgs"))


@unittest.skipUnless(QGIS_LIVE_AVAILABLE, "needs real qgis.core bindings")
class TestChatSavingOffDeletesAfterAWarning(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        why = _boot()
        if why:
            raise unittest.SkipTest(why)

    def setUp(self):
        from cartogen_ai.infrastructure.settings_keys import SETTINGS_PERSIST_CHAT_HISTORY
        self.key = SETTINGS_PERSIST_CHAT_HISTORY
        settings = QgsSettings()
        before = settings.value(self.key, None)
        settings.setValue(self.key, True)
        self.addCleanup(lambda: settings.remove(self.key) if before is None else settings.setValue(self.key, before))
        self.tmp = tempfile.mkdtemp(prefix="cg_r06off_")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.addCleanup(QgsProject.instance().clear)
        self.path = os.path.join(self.tmp, "chat.qgz")
        project = QgsProject.instance()
        project.clear()
        project.setFileName(self.path)

    def _with_chat(self):
        from cartogen_ai.core.agent.chat_persistence import save_chat_history
        self.assertTrue(save_chat_history([{"role": "user", "content": _MARK}, {"role": "assistant", "content": "Noted."}]))
        self.assertTrue(QgsProject.instance().write())
        self.assertIn(_MARK, _qgs_text(self.path))

    def _turn_off_and_ok(self, answer):
        from cartogen_ai.core.ui.settings_dialog import CartogenAiSettingsDialog
        dialog = CartogenAiSettingsDialog()
        dialog.persist_history_checkbox.setChecked(False)
        with patch.object(QMessageBox, "question", return_value=answer) as asked:
            dialog.accept()
        return dialog, asked

    def test_yes_deletes_the_saved_chat_and_turns_saving_off(self):
        self._with_chat()
        _dialog, asked = self._turn_off_and_ok(QMessageBox.StandardButton.Yes)
        asked.assert_called_once()
        self.assertIn("2 messages", asked.call_args.args[2])
        self.assertFalse(QgsSettings().value(self.key, True, type=bool))
        self.assertTrue(QgsProject.instance().write())
        self.assertNotIn(_MARK, _qgs_text(self.path))

    def test_no_keeps_the_chat_and_the_setting(self):
        self._with_chat()
        dialog, asked = self._turn_off_and_ok(QMessageBox.StandardButton.No)
        asked.assert_called_once()
        self.assertTrue(QgsSettings().value(self.key, False, type=bool))
        self.assertTrue(dialog.persist_history_checkbox.isChecked())
        self.assertTrue(QgsProject.instance().write())
        self.assertIn(_MARK, _qgs_text(self.path))

    def test_nothing_saved_means_no_warning(self):
        _dialog, asked = self._turn_off_and_ok(QMessageBox.StandardButton.No)
        asked.assert_not_called()
        self.assertFalse(QgsSettings().value(self.key, True, type=bool))


if __name__ == "__main__":
    unittest.main()
