"""inspect_canvas_visually: the plain-screenshot fallback must not leave its temporary PNG behind (audit 2026-12-18)."""
import os
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from cartogen_ai.core.agent.tools import multimodal_remote_sensing as mrs


class _Canvas:
    def __init__(self):
        self.saved = []

    def saveAsImage(self, path):
        self.saved.append(path)
        with open(path, "wb") as handle:
            handle.write(b"\x89PNG fake")


class TestCanvasFallbackTempFile(unittest.TestCase):
    def _call(self, canvas):
        iface = MagicMock()
        iface.mapCanvas.return_value = canvas
        with patch.object(mrs, "QGIS_AVAILABLE", True), patch.object(mrs, "iface", iface), \
                patch.object(mrs, "_render_capped", side_effect=RuntimeError("no off-screen render")):
            return mrs.inspect_canvas_visually()

    def test_the_fallback_returns_the_picture_and_deletes_its_temp_file(self):
        canvas = _Canvas()
        result = self._call(canvas)
        self.assertTrue(result["success"])
        self.assertTrue(result["image_b64"])
        (path,) = canvas.saved
        self.assertTrue(path.startswith(tempfile.gettempdir()))
        self.assertFalse(os.path.exists(path))

    def test_a_failed_save_still_deletes_the_temp_file(self):
        canvas = _Canvas()
        canvas.saveAsImage = MagicMock(side_effect=OSError("disk full"))
        result = self._call(canvas)
        self.assertIn("error", result)
        # mkstemp names are random, so check through the mock: the path that was handed to saveAsImage is gone
        (call,) = canvas.saveAsImage.call_args_list
        self.assertFalse(os.path.exists(call.args[0]))


if __name__ == "__main__":
    unittest.main()
