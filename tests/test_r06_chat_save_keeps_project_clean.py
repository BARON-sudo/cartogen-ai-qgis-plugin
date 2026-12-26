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


class TestTurnOffWarning(unittest.TestCase):
    """Owner decision 2026-12-26: turning saving off deletes the saved chat, after this warning."""

    def test_the_warning_says_what_is_deleted_and_what_is_not(self):
        from cartogen_ai.core.agent.chat_persistence import turn_off_warning
        text = turn_off_warning(12)
        self.assertIn("12 messages", text)
        self.assertIn("cannot be brought back", text)
        self.assertIn("already shared, keep their own copy", text)
        self.assertTrue(text.endswith("?"))

    def test_no_qgis_means_nothing_stored(self):
        from cartogen_ai.core.agent.chat_persistence import stored_chat_count
        self.assertEqual(stored_chat_count(), 0)


if __name__ == "__main__":
    unittest.main()
