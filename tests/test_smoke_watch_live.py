"""Live check of the evidence watcher (tools/smoke_watch.py) on real QGIS/Qt, in the CI live job: a new line in RESULTS_GUI.csv makes the watcher take the evidence for that row
exactly once, a screenshot that left no file is taken from inside QGIS and reported truthfully, and CARDS_FILLED.md carries the real folder. The evidence collector and the screen capture
are replaced by fakes here. Written without a QGIS install: CI's first run is its first execution."""
import os
import sys
import tempfile
import unittest
from pathlib import Path

try:
    from qgis.core import QgsProject  # noqa: F401
    LIVE = True
except ImportError:
    LIVE = False

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))


@unittest.skipUnless(LIVE, "requires real QGIS")
class TestSmokeWatch(unittest.TestCase):
    def setUp(self):
        from tests.test_chat_widget_live import _boot_qgis
        _boot_qgis()
        import smoke_cards as sc
        import smoke_watch
        self.sc, self.watch = sc, smoke_watch
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.snapped, self.pictures = [], []

    def _watcher(self):
        return self.watch.Watcher(self.tmp.name, lambda row, note: self.snapped.append((row, note)),
                                  capture=lambda path, done=None: self.pictures.append(path))

    def test_a_new_result_line_gets_its_evidence_once_and_existing_lines_are_left_alone(self):
        self.sc.append_result(self.tmp.name, {"row": "OLD", "status": "PASS", "note": "from an earlier session"})
        watcher = self._watcher()
        self.assertEqual(watcher.poll(), [])
        self.sc.append_result(self.tmp.name, {"row": "A1", "status": "PARTIAL", "note": "no page images"})
        self.assertEqual(watcher.poll(), ["A1"])
        self.assertEqual(self.snapped, [("A1", "no page images")])
        self.assertTrue(self.pictures[0].endswith(os.path.join("screens", "A1.png")))
        self.assertEqual(watcher.poll(), [])                                            # not again
        self.assertEqual(len(self.snapped), 1)

    def test_the_watcher_writes_a_heartbeat_so_a_running_timer_is_visible_in_the_log(self):
        watcher = self._watcher()
        for _ in range(self.watch.HEARTBEAT_POLLS):
            watcher.poll()
        self.assertIn("watcher alive", (Path(self.tmp.name) / "watcher.log").read_text(encoding="utf-8"))

    def test_a_line_written_under_a_short_id_gets_its_evidence_under_the_full_card_id(self):
        watcher = self.watch.Watcher(self.tmp.name, lambda row, note: self.snapped.append((row, note)), capture=lambda path, done=None: self.pictures.append(path),
                                     card_ids=["C6-identify-at-point", "C10-raster-inspection"])
        self.sc.append_result(self.tmp.name, {"row": "C6", "status": "PASS", "note": "ok"})
        self.assertEqual(watcher.poll(), ["C6-identify-at-point"])
        self.assertEqual(self.snapped[0][0], "C6-identify-at-point")
        self.assertTrue(self.pictures[0].endswith(os.path.join("screens", "C6-identify-at-point.png")))

    def test_a_failing_snapshot_is_logged_and_never_escapes(self):
        def boom(row, note):
            raise RuntimeError("layer table failed")
        watcher = self.watch.Watcher(self.tmp.name, boom, capture=lambda path, done=None: None)
        self.sc.append_result(self.tmp.name, {"row": "B1", "status": "PASS", "note": "x"})
        self.assertEqual(watcher.poll(), ["B1"])                                        # no exception
        self.assertIn("taking the evidence for B1", (Path(self.tmp.name) / "watcher.log").read_text(encoding="utf-8"))
        self.assertIn("RuntimeError", (Path(self.tmp.name) / "watcher_errors.txt").read_text(encoding="utf-8"))

    def test_the_row_picture_is_qgis_from_inside_first_and_the_window_capture_only_when_that_fails(self):
        """Second Haiku run, 2026-12-28: the whole-screen copy showed the Claude app in front on all 13 rows. The picture now comes from QGIS's own windows."""
        told, started = [], []
        path = os.path.join(self.tmp.name, "screens", "X1-shot.png")
        ok = self.watch.capture_with_fallback(path, start=lambda p: started.append(p) or True, grab=lambda p: self._picture(p) and 1,
                                              schedule=lambda _ms, fn: fn(), done=lambda ok, how: told.append((ok, how)))
        self.assertTrue(ok)
        self.assertEqual(started, [])                                                       # the inside picture was good: no outside capture
        self.assertTrue(told[0][0])
        self.assertIn("QGIS windows picture (1 window", told[0][1])
        told.clear()
        # a flat picture (what a black PrintWindow or an empty window gives) is refused and the outside window capture is tried instead
        self.watch.capture_with_fallback(path, start=lambda p: started.append(p) or True, grab=lambda p: self._picture(p, flat=True) and 1,
                                         schedule=lambda _ms, fn: fn(), done=lambda ok, how: told.append((ok, how)))
        self.assertEqual(started, [path])
        self.assertFalse(told[0][0])                                                        # the fake outside capture wrote nothing: said so, not hidden
        self.assertIn("almost one colour", told[0][1])
        self.assertFalse(os.path.exists(path))                                              # the refused picture is not left as the row's evidence
        told.clear()
        self.watch.capture_with_fallback(path, start=lambda _p: True, grab=lambda _p: (_ for _ in ()).throw(RuntimeError("x")),
                                         schedule=lambda _ms, fn: fn(), done=lambda ok, how: told.append((ok, how)))
        self.assertFalse(told[0][0])                                                        # reported, not raised
        self.assertIn("RuntimeError", told[0][1])

    def _picture(self, path, flat=False):
        from qgis.PyQt.QtGui import QColor, QImage, QPainter
        image = QImage(400, 300, QImage.Format.Format_RGB32)
        image.fill(QColor("#202020"))
        if not flat:
            painter = QPainter(image)
            for i, colour in enumerate(("#ff0000", "#00aa00", "#0000ff", "#ffffff", "#ffaa00")):
                painter.fillRect(i * 80, 0, 80, 300, QColor(colour))
            painter.end()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        return image.save(path)

    def test_the_inside_picture_shows_qgis_windows_and_not_what_is_in_front(self):
        from qgis.PyQt.QtCore import Qt
        from qgis.PyQt.QtGui import QImage
        from qgis.PyQt.QtWidgets import QDockWidget, QLabel, QMainWindow
        from qgis.PyQt.QtWidgets import QHBoxLayout, QWidget
        main = QMainWindow()
        central = QWidget()
        row = QHBoxLayout(central)
        for colour in ("#1c7a4d", "#d7801a", "#308cc6", "#f0f0f0"):            # a map canvas, a toolbar and a layer list are never one colour
            label = QLabel("QGIS stand-in")
            label.setStyleSheet(f"background: {colour}; color: black;")
            row.addWidget(label)
        main.setCentralWidget(central)
        main.setGeometry(100, 100, 900, 600)
        dock = QDockWidget("Cartogen AI", main)
        dock.setWidget(QLabel("panel"))
        main.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, dock)
        dock.setFloating(True)
        dock.setGeometry(1100, 150, 360, 500)
        main.show()
        dock.show()
        self.addCleanup(main.close)
        path = os.path.join(self.tmp.name, "screens", "X2.png")
        drawn = self.watch._grab_window(path, windows=[main, dock])
        self.assertEqual(drawn, 2)
        image = QImage(path)
        self.assertGreaterEqual(image.width(), 1360)                                        # both windows, side by side as on the screen
        self.assertEqual(QImage(path).pixelColor(110, 300).name(), "#1c7a4d")               # the main window's own colour, not another program's
        self.assertTrue(*self.watch.picture_shows_qgis(path))
        self.assertIn(main, self.watch.qgis_windows())
        self.assertIsInstance(self.watch.qgis_windows()[0], QMainWindow)                     # a main window is drawn first, panels and dialogs over it


if __name__ == "__main__":
    unittest.main()
