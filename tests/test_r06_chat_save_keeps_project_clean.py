"""R06 (merged register A09/N7, B3): saving the chat into the open project must not mark it as changed by itself. The QGIS half, with a real
project and the saved .qgz read back, is tests/test_chat_does_not_mark_the_project_changed_live.py."""
import unittest
from unittest.mock import MagicMock

from cartogen_ai.core.agent.chat_persistence import _without_marking_changed


def _project(dirty):
    project = MagicMock()
    state = {"dirty": dirty}
    project.isDirty.side_effect = lambda: state["dirty"]
    project.setDirty.side_effect = lambda value=True: state.update(dirty=value)
    return project, state


class TestChatSaveKeepsTheProjectClean(unittest.TestCase):
    def test_a_clean_project_stays_clean(self):
        project, state = _project(False)
        with _without_marking_changed(project):
            project.setDirty(True)          # what writeEntry / setCustomVariables do
        self.assertFalse(state["dirty"])

    def test_a_changed_project_stays_changed(self):
        project, state = _project(True)
        with _without_marking_changed(project):
            pass
        self.assertTrue(state["dirty"])
        project.setDirty.assert_not_called()

    def test_clean_again_even_when_the_write_raises(self):
        project, state = _project(False)
        with self.assertRaises(RuntimeError), _without_marking_changed(project):
            project.setDirty(True)
            raise RuntimeError("write failed")
        self.assertFalse(state["dirty"])

    def test_a_project_that_cannot_say_is_left_alone(self):
        project = MagicMock()
        project.isDirty.side_effect = AttributeError
        with _without_marking_changed(project):
            pass
        project.setDirty.assert_not_called()


if __name__ == "__main__":
    unittest.main()
