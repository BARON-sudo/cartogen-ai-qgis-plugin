"""core/gdal_quiet.py: the GDAL error printout is silenced only inside the block, and the block works where osgeo is missing (PLAN-106)."""
import sys
import types
import unittest
from unittest import mock

from cartogen_ai.core.gdal_quiet import quiet_gdal_errors


class TestQuietGdalErrors(unittest.TestCase):
    def test_the_quiet_handler_is_pushed_for_the_block_and_popped_after_it_even_on_an_error(self):
        calls = []
        gdal = types.SimpleNamespace(PushErrorHandler=lambda name: calls.append(("push", name)), PopErrorHandler=lambda: calls.append(("pop",)))
        with mock.patch.dict(sys.modules, {"osgeo": types.SimpleNamespace(gdal=gdal), "osgeo.gdal": gdal}):
            with quiet_gdal_errors():
                self.assertEqual(calls, [("push", "CPLQuietErrorHandler")])
            with self.assertRaises(ValueError), quiet_gdal_errors():
                raise ValueError("export failed")
        self.assertEqual(calls, [("push", "CPLQuietErrorHandler"), ("pop",), ("push", "CPLQuietErrorHandler"), ("pop",)])

    def test_without_osgeo_the_block_still_runs(self):
        with mock.patch.dict(sys.modules, {"osgeo": None}):
            ran = []
            with quiet_gdal_errors():
                ran.append(1)
        self.assertEqual(ran, [1])


if __name__ == "__main__":
    unittest.main()
