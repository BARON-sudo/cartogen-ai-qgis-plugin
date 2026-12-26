"""R08 (merged register N6), real QGIS in the CI live job: save_project to a path that holds another file leaves that file untouched until the
person applies the card, and a save QGIS cannot write keeps the project's own file name. Offline half: tests/test_r08_save_asks_before_replacing.py."""
import os
import shutil
import tempfile
import unittest

from tests.test_network_units_live import QGIS_LIVE_AVAILABLE, _boot

if QGIS_LIVE_AVAILABLE:
    from qgis.core import QgsProject


def _read(path):
    with open(path, "rb") as f:
        return f.read()


@unittest.skipUnless(QGIS_LIVE_AVAILABLE, "needs real qgis.core bindings")
class TestSaveAsksBeforeReplacing(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        why = _boot()
        if why:
            raise unittest.SkipTest(why)

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="cg_r08_")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.addCleanup(QgsProject.instance().clear)
        self.other = os.path.join(self.tmp, "someone_elses.qgz")
        with open(self.other, "wb") as f:
            f.write(b"not this project")
        self.mine = os.path.join(self.tmp, "mine.qgz")
        project = QgsProject.instance()
        project.clear()
        project.setFileName(self.mine)
        self.assertTrue(project.write())

    def test_the_other_file_is_untouched_until_apply(self):
        from cartogen_ai.core.agent.tools.project_tools import save_project
        res = save_project(self.other)
        self.assertEqual(res.get("status"), "PREVIEW_REQUIRED", res)
        self.assertEqual(_read(self.other), b"not this project")
        self.assertEqual(os.path.normcase(QgsProject.instance().fileName()), os.path.normcase(self.mine))
        res = save_project(**res["arguments"])
        self.assertTrue(res.get("success"), res)
        self.assertNotEqual(_read(self.other), b"not this project")

    def test_a_failed_save_keeps_the_project_s_file_name(self):
        from cartogen_ai.core.agent.tools.project_tools import save_project
        blocked = os.path.join(self.tmp, "a_file_not_a_folder")
        with open(blocked, "wb") as f:
            f.write(b"x")
        res = save_project(os.path.join(blocked, "inside.qgz"))
        self.assertIn("error", res)
        self.assertEqual(os.path.normcase(QgsProject.instance().fileName()), os.path.normcase(self.mine))


if __name__ == "__main__":
    unittest.main()
