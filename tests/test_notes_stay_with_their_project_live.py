"""R07 (merged register N5), real QGIS in the CI live job: a note made in project A is not shown in project B, and B's saved .qgz holds none
of A's notes, with note persistence on. The orchestrator's own project-switch step (reset_project_scoped_state) is what switches the
notes manager, as it does when the person opens another project. Offline half: tests/test_r07_notes_stay_with_their_project.py."""
import json
import os
import shutil
import tempfile
import unittest

from tests.test_network_units_live import QGIS_LIVE_AVAILABLE, _boot

if QGIS_LIVE_AVAILABLE:
    from qgis.core import QgsProject, QgsSettings


def _notes_in_saved_project(path):
    """The notes property as a fresh read of the saved file has it (a second QgsProject, so nothing comes from the open one)."""
    from cartogen_ai.infrastructure.settings_keys import PROJECT_PROPERTY_MEMORY
    from cartogen_ai.core.agent.memory import get_project_custom_property
    reader = QgsProject()
    assert reader.read(path), path
    return json.loads(get_project_custom_property(reader, PROJECT_PROPERTY_MEMORY, "{}") or "{}")


@unittest.skipUnless(QGIS_LIVE_AVAILABLE, "needs real qgis.core bindings")
class TestNotesStayWithTheirProject(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        why = _boot()
        if why:
            raise unittest.SkipTest(why)

    def setUp(self):
        from cartogen_ai.infrastructure.settings_keys import SETTINGS_PERSIST_PROJECT_MEMORY
        settings = QgsSettings()
        before = settings.value(SETTINGS_PERSIST_PROJECT_MEMORY, None)
        settings.setValue(SETTINGS_PERSIST_PROJECT_MEMORY, True)
        self.addCleanup(lambda: settings.remove(SETTINGS_PERSIST_PROJECT_MEMORY) if before is None
                        else settings.setValue(SETTINGS_PERSIST_PROJECT_MEMORY, before))
        self.tmp = tempfile.mkdtemp(prefix="cg_r07_")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.addCleanup(QgsProject.instance().clear)
        self.a_path, self.b_path = os.path.join(self.tmp, "A.qgz"), os.path.join(self.tmp, "B.qgz")

        from unittest.mock import MagicMock
        from cartogen_ai.core.agent.agent_orchestrator import CartogenAi
        from cartogen_ai.core.agent.memory import SpatialMemoryManager
        project = QgsProject.instance()
        project.clear()
        project.setFileName(self.a_path)
        self.agent = CartogenAi.__new__(CartogenAi)
        self.agent.task_manager = MagicMock()
        self.agent._transaction_log = MagicMock()
        self.agent.memory_manager = SpatialMemoryManager()
        self.agent.memory_manager.store_project_note("site", "Zaatari camp")
        self.assertTrue(project.write())

    def _open_b(self):
        project = QgsProject.instance()
        project.clear()
        project.setFileName(self.b_path)
        self.agent.reset_project_scoped_state()

    def test_project_b_shows_none_of_a_s_notes(self):
        self._open_b()
        self.assertEqual(self.agent.memory_manager.get_project_notes(), {})

    def test_project_b_s_saved_file_holds_only_its_own_note(self):
        self._open_b()
        self.agent.memory_manager.store_project_note("road", "closed")
        self.assertTrue(QgsProject.instance().write())
        self.assertEqual(_notes_in_saved_project(self.b_path), {"road": "closed"})
        self.assertEqual(_notes_in_saved_project(self.a_path), {"site": "Zaatari camp"})


if __name__ == "__main__":
    unittest.main()
