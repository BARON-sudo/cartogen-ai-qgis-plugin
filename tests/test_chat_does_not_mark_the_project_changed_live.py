"""R06 (merged register A09/N7, B3), real QGIS in the CI live job: a chat turn no longer marks the project as changed (1.20.0 did, after every
turn, so QGIS asked to save on close after a chat that changed nothing), the chat still goes into the .qgz when the person saves, and
"Clear Saved Chat" leaves none of it in the file once the project is saved again. Offline half: tests/test_r06_chat_save_keeps_project_clean.py.

Not covered here, because they wait on Baron's decision (PLAN-118): asking on first use whether to keep the chat, and turning the setting off
also clearing the stored chat."""
import os
import shutil
import tempfile
import unittest
import zipfile

from tests.test_network_units_live import QGIS_LIVE_AVAILABLE, _boot

if QGIS_LIVE_AVAILABLE:
    from qgis.core import QgsProject, QgsSettings

_MARK = "Zaatari water points question R06"


def _qgs_text(path):
    with zipfile.ZipFile(path) as z:
        return "".join(z.read(n).decode("utf-8", "replace") for n in z.namelist() if n.endswith(".qgs"))


@unittest.skipUnless(QGIS_LIVE_AVAILABLE, "needs real qgis.core bindings")
class TestChatDoesNotMarkTheProjectChanged(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        why = _boot()
        if why:
            raise unittest.SkipTest(why)

    def setUp(self):
        from cartogen_ai.infrastructure.settings_keys import SETTINGS_PERSIST_CHAT_HISTORY
        settings = QgsSettings()
        before = settings.value(SETTINGS_PERSIST_CHAT_HISTORY, None)
        settings.setValue(SETTINGS_PERSIST_CHAT_HISTORY, True)
        self.addCleanup(lambda: settings.remove(SETTINGS_PERSIST_CHAT_HISTORY) if before is None
                        else settings.setValue(SETTINGS_PERSIST_CHAT_HISTORY, before))
        self.tmp = tempfile.mkdtemp(prefix="cg_r06_")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.addCleanup(QgsProject.instance().clear)
        self.path = os.path.join(self.tmp, "chat.qgz")
        project = QgsProject.instance()
        project.clear()
        project.setFileName(self.path)
        self.assertTrue(project.write())
        self.assertFalse(project.isDirty())

    def _turn(self):
        from cartogen_ai.core.agent.chat_persistence import save_chat_history
        self.assertTrue(save_chat_history([{"role": "user", "content": _MARK}, {"role": "assistant", "content": "Here they are."}]))

    def test_a_chat_turn_leaves_the_project_unchanged(self):
        self._turn()
        self.assertFalse(QgsProject.instance().isDirty())

    def test_a_project_already_changed_stays_changed(self):
        QgsProject.instance().setDirty(True)
        self._turn()
        self.assertTrue(QgsProject.instance().isDirty())

    def test_the_chat_goes_into_the_file_at_save(self):
        self._turn()
        self.assertTrue(QgsProject.instance().write())
        self.assertIn(_MARK, _qgs_text(self.path))

    def test_clear_saved_chat_leaves_none_in_the_file(self):
        from cartogen_ai.core.agent.chat_persistence import clear_saved_chat_history
        self._turn()
        self.assertTrue(QgsProject.instance().write())
        clear_saved_chat_history()
        self.assertTrue(QgsProject.instance().write())
        self.assertNotIn(_MARK, _qgs_text(self.path))


if __name__ == "__main__":
    unittest.main()
