"""BUG-2026-12-24-1: a layer made from a downloaded temporary file must not read that file, because the two-phase caller deletes it right after the layer is added.

On Linux the deleted file stayed readable through the open handle until OGR reopened it, then the layer (and a print layout made from it) drew nothing while it still
reported its feature count (docs-example runs on QGIS 4.2.2, GitHub runs 51478609259 and 51482665451). These tests fail on the old code, where QgsVectorLayer was
given the temporary path itself."""
import os
import tempfile
import unittest
from typing import ClassVar
from unittest import mock

from cartogen_ai.core.agent.tools import hdx_resource_tool as hr
from cartogen_ai.core.agent.tools import humanitarian_tools as ht

_GEOJSON = '{"type":"FeatureCollection","features":[{"type":"Feature","properties":{"n":1},"geometry":{"type":"Point","coordinates":[36,31]}}]}'


def _temp_download(suffix=".geojson"):
    fd, path = tempfile.mkstemp(suffix=suffix)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(_GEOJSON)
    return path


class TestOwnedCopy(unittest.TestCase):
    def test_the_copy_survives_the_deletion_of_the_download(self):
        src = _temp_download()
        copy = ht._layer_owned_copy(src, "JOR_ADM1_boundary_hdx")
        os.remove(src)
        self.assertNotEqual(copy, src)
        self.assertTrue(os.path.isfile(copy))
        with open(copy, encoding="utf-8") as fh:
            self.assertEqual(fh.read(), _GEOJSON)
        # named after the layer, so a layout footer names a readable file and not tmpXXXX.geojson
        self.assertEqual(os.path.basename(copy), "JOR_ADM1_boundary_hdx.geojson")

    def test_a_layer_name_cannot_steer_the_copy_out_of_its_folder(self):
        # R01 (1.20.1): the copy now goes under the kept-downloads root (offline: a folder in the temp dir, see _kept_downloads.kept_downloads_root).
        from cartogen_ai.core.agent.tools import _kept_downloads as kd
        src = _temp_download()
        self.addCleanup(os.remove, src)
        copy = ht._layer_owned_copy(src, "../../etc/x y")
        self.addCleanup(kd.drop_kept, copy)
        self.assertEqual(os.path.dirname(os.path.dirname(copy)), kd.kept_downloads_root())
        self.assertNotIn("..", os.path.basename(copy))
        self.assertTrue(os.path.basename(os.path.dirname(copy)).startswith("dl_"))

    def test_a_failed_copy_returns_none_never_the_download(self):
        # R01/N3 (1.20.1): this used to return the download itself, which the caller deletes next, so the layer lost its file anyway.
        missing = os.path.join(tempfile.gettempdir(), "cartogen_no_such_download.geojson")
        self.assertIsNone(ht._layer_owned_copy(missing, "x"))

    def test_the_copy_is_dropped_when_the_layer_could_not_be_made(self):
        src = _temp_download()
        self.addCleanup(os.remove, src)
        copy = ht._layer_owned_copy(src, "bad")
        ht._drop_owned_copy(copy, src)
        self.assertFalse(os.path.exists(copy))
        self.assertTrue(os.path.exists(src))     # never the caller's file


class _FakeLayer:
    opened: ClassVar[list] = []

    def __init__(self, path, name, provider):
        _FakeLayer.opened.append(path)

    def isValid(self):
        return False


class TestAddPhasesOpenTheCopy(unittest.TestCase):
    def setUp(self):
        _FakeLayer.opened = []
        self.src = _temp_download()
        self.addCleanup(lambda: os.path.exists(self.src) and os.remove(self.src))

    def _check(self, phase, fetch_result):
        with mock.patch.object(ht, "QGIS_AVAILABLE", True), mock.patch.object(ht, "QgsVectorLayer", _FakeLayer, create=True), \
                mock.patch.object(ht, "QgsProject", mock.MagicMock(), create=True):
            phase(fetch_result)
        self.assertEqual(len(_FakeLayer.opened), 1)
        self.assertNotEqual(_FakeLayer.opened[0], self.src, "the layer must not read the temporary download its caller deletes")

    def test_hdx_admin_boundaries(self):
        self._check(ht.add_hdx_admin_boundaries_layer_main_thread_phase, {"local_path": self.src, "iso3": "JOR", "admin_level": "ADM1"})

    def test_geoboundaries(self):
        self._check(ht.add_geoboundaries_layer_main_thread_phase, {"local_path": self.src, "iso3": "JOR", "admin_level": "ADM1"})

    def test_building_footprints(self):
        self._check(ht.add_building_footprints_layer_main_thread_phase, {"local_path": self.src, "location": "Amman"})

    def test_osm(self):
        self._check(ht.add_osm_layer_main_thread_phase, {"local_path": self.src, "layer_name": "OSM_Features"})


class TestHdxResourceMarksTheDownload(unittest.TestCase):
    def test_the_loader_is_told_the_file_is_a_download_so_it_keeps_a_copy(self):
        # R01 (1.20.1): the copy is made inside add_layer_from_path for every format (tests/test_r01_downloads_keep_their_file.py). A source label
        # is what marks the file as a download there, so HDX always passes one, also when it has no source URL (it used to pass None).
        src = _temp_download()
        self.addCleanup(lambda: os.path.exists(src) and os.remove(src))
        seen = []
        fetch = {"local_path": src, "dataset": {"name": "d"}, "resource": {"name": "r.geojson"}, "source_url": None}
        with mock.patch.object(hr, "add_layer_from_path", lambda path, name, label, *a, **k: seen.append((path, label)) or {"error": "stop"}):
            hr.add_hdx_resource_layer_main_thread_phase(fetch)
        self.assertEqual(len(seen), 1)
        self.assertTrue(seen[0][1], "a source label must mark the file as a download")
        self.assertTrue(str(seen[0][1]).endswith(".geojson"), "the label keeps the extension the loader reads")


if __name__ == "__main__":
    unittest.main()
