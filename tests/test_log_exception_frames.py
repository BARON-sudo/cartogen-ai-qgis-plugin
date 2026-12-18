"""logger.log_exception_frames: where an unexpected exception was raised reaches the QGIS log, without what it said.

Audit 2026-12-18: seven callback and dispatch sites guarded a Qt slot with `traceback.print_exc()`, which writes to stderr (invisible
inside QGIS unless the Python console is open) and prints the exception message, which can carry a layer name or a path."""
import pathlib
import unittest
from unittest.mock import patch

from cartogen_ai.core import logger

SRC = pathlib.Path(__file__).resolve().parents[1] / "src"
ROOT_FILES = [pathlib.Path(__file__).resolve().parents[1] / "plugin_main.py"]


def _boom():
    raise ValueError("secret layer name 'Hospitals_Gaza'")


class TestLogExceptionFrames(unittest.TestCase):
    def _lines(self, **kwargs):
        with patch.object(logger, "log_error") as err:
            try:
                _boom()
            except ValueError as exc:
                logger.log_exception_frames("callback_failed", exc if kwargs.get("explicit") else None, tag="Test")
        return [call.args[0] for call in err.call_args_list]

    def test_logs_class_and_frames_but_not_the_message(self):
        (line,) = self._lines(explicit=True)
        self.assertIn("callback_failed", line)
        self.assertIn("error_class=ValueError", line)
        self.assertIn("test_log_exception_frames.py", line)
        self.assertIn("in _boom", line)
        self.assertNotIn("Hospitals_Gaza", line)

    def test_uses_the_exception_being_handled_when_none_is_passed(self):
        (line,) = self._lines()
        self.assertIn("error_class=ValueError", line)

    def test_innermost_frame_comes_first_and_no_directory_is_logged(self):
        (line,) = self._lines(explicit=True)
        self.assertLess(line.index("in _boom"), line.index("in _lines"))
        self.assertNotIn("/", line)
        self.assertNotIn("\\", line)

    def test_without_an_exception_it_still_logs_the_event(self):
        with patch.object(logger, "log_event") as event:
            logger.log_exception_frames("nothing_raised", tag="Test")
        event.assert_called_once_with("nothing_raised", tag="Test", error=True)

    def test_never_raises_when_logging_itself_fails(self):
        with patch.object(logger, "log_error", side_effect=[RuntimeError("sink down"), None]):
            try:
                _boom()
            except ValueError as exc:
                logger.log_exception_frames("callback_failed", exc, tag="Test")


class TestNoStderrTracebacksInShippedCode(unittest.TestCase):
    def test_print_exc_is_not_used(self):
        offenders = [str(p) for p in [*SRC.rglob("*.py"), *ROOT_FILES] if "traceback.print_exc" in p.read_text(encoding="utf-8")]
        self.assertEqual(offenders, [], "use logger.log_exception_frames, which reaches the QGIS Log Messages panel")


if __name__ == "__main__":
    unittest.main()
