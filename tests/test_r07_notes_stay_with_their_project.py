"""R07 (merged register N5, task list phase 2): the orchestrator is cached across projects, and its notes manager was built once, so the
first project's notes and sidecar database followed the person into every project opened after it. With persistence on, project B's next
note copied A's notes into B's .qgz, and clearing notes in B emptied A's sidecar file. The live half (real QgsProject, a saved .qgz read
back) is tests/test_notes_stay_with_their_project_live.py."""
import os
import sqlite3
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from cartogen_ai.core.agent import memory
from cartogen_ai.core.agent.agent_orchestrator import CartogenAi


class _Paths:
    def __init__(self, folder):
        self.current = os.path.join(folder, "A_spatial_memory.sqlite")

    def __call__(self, _self=None):
        return self.current


def _notes_in(path):
    with sqlite3.connect(path) as conn:
        rows = conn.execute("SELECT key FROM spatial_notes WHERE scope = 'project'").fetchall()
    conn.close()
    return [r[0] for r in rows]


class TestNotesStayWithTheirProject(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp()
        self.paths = _Paths(self.folder)
        patches = [patch.object(memory.SpatialMemoryManager, "_get_db_path", lambda _s: self.paths.current),
                   patch.object(memory, "is_project_memory_persist_enabled", lambda: True)]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.manager = memory.SpatialMemoryManager()
        self.manager.store_project_note("site", "Zaatari camp")
        self.manager.log_spatial_action("buffer_analysis", "{}")

    def _open_b(self):
        self.paths.current = os.path.join(self.folder, "B_spatial_memory.sqlite")
        self.manager.switch_project()

    def test_project_b_shows_none_of_a_s_notes(self):
        self._open_b()
        self.assertEqual(self.manager.get_project_notes(), {})

    def test_project_b_shows_none_of_a_s_actions(self):
        self._open_b()
        self.assertEqual(self.manager.get_action_history(), [])

    def test_a_note_in_b_goes_to_b_s_file(self):
        self._open_b()
        self.manager.store_project_note("road", "closed")
        self.assertEqual(_notes_in(os.path.join(self.folder, "B_spatial_memory.sqlite")), ["road"])
        self.assertEqual(_notes_in(os.path.join(self.folder, "A_spatial_memory.sqlite")), ["site"])

    def test_clearing_notes_in_b_leaves_a_s_file(self):
        self._open_b()
        self.manager.clear_project_notes()
        self.assertEqual(_notes_in(os.path.join(self.folder, "A_spatial_memory.sqlite")), ["site"])

    def test_back_in_a_its_notes_come_back_from_its_file(self):
        self._open_b()
        self.paths.current = os.path.join(self.folder, "A_spatial_memory.sqlite")
        self.manager.switch_project()
        self.assertEqual(self.manager.get_project_notes(), {"site": "Zaatari camp"})


class TestProjectSwitchRebuildsTheNotes(unittest.TestCase):
    def test_reset_project_scoped_state_switches_the_notes_manager(self):
        a = CartogenAi.__new__(CartogenAi)
        a.task_manager = MagicMock()
        a._transaction_log = MagicMock()
        a.memory_manager = MagicMock()
        a.reset_project_scoped_state()
        a.memory_manager.switch_project.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
