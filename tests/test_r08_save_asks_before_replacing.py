"""R08 (merged register N6, task list phase 2): save_project with an output_path wrote over whatever file was there with no question, and a
failed save left the project renamed to the new path, so the next plain save went there too. Now saving over a file that is not this
project's own file stops at a confirmation card, and a failed save keeps the old name. The live half is
tests/test_save_asks_before_replacing_live.py."""
import os
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from cartogen_ai.core.agent.tools import project_tools as pt


def _project(current, writes=True):
    instance = MagicMock()
    state = {"name": current}
    instance.fileName.side_effect = lambda: state["name"]
    instance.setFileName.side_effect = lambda n: state.update(name=n)
    instance.write.return_value = writes
    instance.mapLayers.return_value = {}
    return instance, state


class TestSaveAsksBeforeReplacing(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp()
        self.mine = os.path.join(self.folder, "mine.qgz")
        self.other = os.path.join(self.folder, "other.qgz")
        for path in (self.mine, self.other):
            with open(path, "wb") as f:
                f.write(b"x")
        for p in (patch.object(pt, "QGIS_AVAILABLE", True), patch.object(pt, "resolve_output_path", lambda p: p)):
            p.start()
            self.addCleanup(p.stop)

    def _save(self, instance, *args, **kwargs):
        with patch.object(pt, "QgsProject", create=True) as cls:
            cls.instance.return_value = instance
            return pt.save_project(*args, **kwargs)

    def test_saving_over_another_file_asks_first(self):
        instance, state = _project(self.mine)
        res = self._save(instance, self.other)
        self.assertEqual(res["status"], "PREVIEW_REQUIRED")
        self.assertTrue(res["is_destructive"])
        self.assertEqual(res["arguments"], {"output_path": self.other, "confirmed": True})
        instance.write.assert_not_called()
        self.assertEqual(state["name"], self.mine)

    def test_the_person_s_apply_replaces_it(self):
        instance, state = _project(self.mine)
        res = self._save(instance, self.other, confirmed=True)
        self.assertTrue(res["success"])
        self.assertEqual(state["name"], self.other)

    def test_saving_to_the_project_s_own_file_asks_nothing(self):
        instance, _ = _project(self.mine)
        self.assertTrue(self._save(instance, self.mine)["success"])

    def test_a_new_file_asks_nothing(self):
        instance, _ = _project(self.mine)
        self.assertTrue(self._save(instance, os.path.join(self.folder, "new.qgz"))["success"])

    def test_a_plain_save_asks_nothing(self):
        instance, _ = _project(self.mine)
        self.assertTrue(self._save(instance)["success"])

    def test_a_failed_save_keeps_the_old_name(self):
        instance, state = _project(self.mine, writes=False)
        res = self._save(instance, os.path.join(self.folder, "new.qgz"))
        self.assertIn("error", res)
        self.assertEqual(state["name"], self.mine)

    def test_a_save_that_raises_keeps_the_old_name(self):
        instance, state = _project(self.mine)
        instance.write.side_effect = OSError("disk full")
        res = self._save(instance, os.path.join(self.folder, "new.qgz"))
        self.assertIn("disk full", res["error"])
        self.assertEqual(state["name"], self.mine)

    def test_same_file_ignores_case_and_separators_where_the_os_does(self):
        self.assertTrue(pt._same_file(self.mine, os.path.join(self.folder, ".", "mine.qgz")))
        self.assertFalse(pt._same_file(self.mine, ""))


class TestTheRegisteredToolIsSaveProject(unittest.TestCase):
    def test_registry_points_at_save_project(self):
        # A helper written between the decorator and the function once took the tool's name (caught by the live test).
        from cartogen_ai.core.agent.tools.registry import TOOL_REGISTRY
        func = TOOL_REGISTRY["save_project"]
        self.assertEqual(getattr(func, "__wrapped__", func).__name__, "save_project")


if __name__ == "__main__":
    unittest.main()
