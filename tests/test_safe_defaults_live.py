"""Phase 5 of the 1.20.1 task list (PLAN-121), live QGIS: a PNG layout export writes no GDAL update-access error (R33), and unload's shutdown
stops a real QgsTask and waits for it (R34). CI-only: the Docker QGIS run is the execution evidence."""
import os
import tempfile
import time
import unittest

try:
    from qgis.core import QgsApplication, QgsLayoutExporter, QgsProject, QgsRectangle, QgsTask
    QGIS_LIVE_AVAILABLE = True
except ImportError:
    QGIS_LIVE_AVAILABLE = False


def _boot_qgis():
    from tests.test_chat_widget_live import _boot_qgis as _shared_boot
    return _shared_boot()


def _captured_stderr(fn):
    """Runs fn() with the process's stderr (file descriptor 2, where GDAL writes) sent to a file; returns (result, text)."""
    handle, path = tempfile.mkstemp()
    saved = os.dup(2)
    try:
        os.dup2(handle, 2)
        result = fn()
    finally:
        os.dup2(saved, 2)
        os.close(saved)
        os.close(handle)
    with open(path, encoding="utf-8", errors="replace") as f:
        text = f.read()
    os.remove(path)
    return result, text


@unittest.skipUnless(QGIS_LIVE_AVAILABLE, "requires real QGIS")
class TestPngExportIsQuiet(unittest.TestCase):
    def setUp(self):
        _boot_qgis()
        from qgis.core import QgsLayoutItemMap, QgsLayoutSize, QgsPrintLayout
        QgsProject.instance().clear()
        self.layout = QgsPrintLayout(QgsProject.instance())
        self.layout.initializeDefaults()
        item = QgsLayoutItemMap(self.layout)
        item.attemptResize(QgsLayoutSize(100, 100))
        item.zoomToExtent(QgsRectangle(35, 31, 36, 32))
        self.layout.addLayoutItem(item)
        self.dir = tempfile.mkdtemp()

    def test_no_update_access_error_and_the_file_is_checked(self):
        from cartogen_ai.core.agent.tools._image_export import export_image
        settings = QgsLayoutExporter.ImageExportSettings()
        settings.dpi = 50
        path = os.path.join(self.dir, "map.png")
        (code, problem), text = _captured_stderr(lambda: export_image(QgsLayoutExporter(self.layout), path, settings))
        self.assertEqual(code, QgsLayoutExporter.ExportResult.Success)
        self.assertIsNone(problem)
        self.assertNotIn("does not support update access", text)

    def test_the_plain_export_still_shows_the_error_so_the_test_can_see_it(self):
        settings = QgsLayoutExporter.ImageExportSettings()
        settings.dpi = 50
        path = os.path.join(self.dir, "plain.png")
        _code, text = _captured_stderr(lambda: QgsLayoutExporter(self.layout).exportToImage(path, settings))
        self.assertIn("does not support update access", text)


@unittest.skipUnless(QGIS_LIVE_AVAILABLE, "requires real QGIS")
class TestShutdownStopsARealTask(unittest.TestCase):
    def test_an_abandoned_task_is_cancelled_and_waited_for(self):
        _boot_qgis()
        from cartogen_ai.core import _background_processing as bp

        class Slow(QgsTask):
            def run(self):
                for _ in range(200):
                    if self.isCanceled():
                        return False
                    time.sleep(0.02)
                return True

        task = Slow("slow", QgsTask.Flag.CanCancel)
        QgsApplication.taskManager().addTask(task)
        deadline = time.monotonic() + 5
        while task.status() != QgsTask.TaskStatus.Running and time.monotonic() < deadline:
            QgsApplication.processEvents()
            time.sleep(0.01)
        feedback = type("F", (), {"cancel": lambda self: None})()
        before = list(bp._ABANDONED)
        bp._ABANDONED[:] = [(task, None, feedback, None, None)]
        try:
            left = bp.shutdown(wait_s=3.0)
        finally:
            bp._ABANDONED[:] = before
        self.assertEqual(left, 0)
        self.assertEqual(task.status(), QgsTask.TaskStatus.Terminated)


if __name__ == "__main__":
    unittest.main()
