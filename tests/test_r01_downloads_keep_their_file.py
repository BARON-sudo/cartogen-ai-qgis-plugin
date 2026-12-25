"""R01 of the 1.20.0 merged findings register (Baron's QGIS audit A01, A04; code audit N1, N3), fixed for 1.20.1.

A layer made from a download read the temporary file its caller deletes next. On Linux it then read zero features and the saved .qgz held an
invalid layer (native, HDX Jordan file). Each test here fails on 1.20.0: there the layer was opened on the download itself, a failed copy fell
back to the download, and an archive that could not be unpacked fell back to /vsizip/ of the deleted zip. The real-QGIS half (delete the
download, reload the layer, count its features, save and reopen the project) is tests/test_downloads_keep_their_file_live.py."""
import os
import shutil
import tempfile
import unittest
import zipfile
from unittest import mock

from cartogen_ai.core.agent.tools import _kept_downloads as kd
from cartogen_ai.core.agent.tools import humanitarian_tools as ht
from cartogen_ai.core.agent.tools import vector_tools as vt

_GEOJSON = b'{"type":"FeatureCollection","features":[{"type":"Feature","properties":{"n":1},"geometry":{"type":"Point","coordinates":[36,31]}}]}'
_VT = "cartogen_ai.core.agent.tools.vector_tools"


class _Root(unittest.TestCase):
    """Every test gets its own kept-downloads root, so nothing is left behind and the folder can be checked."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="cg_r01_")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.root = os.path.join(self.tmp, "kept")
        patcher = mock.patch.object(kd, "kept_downloads_root", return_value=self.root)
        patcher.start()
        self.addCleanup(patcher.stop)

    def download(self, name="tmp_dl.geojson", data=_GEOJSON):
        path = os.path.join(self.tmp, name)
        with open(path, "wb") as fh:
            fh.write(data)
        return path

    def zip_download(self, member="health.geojson", name="tmp_dl.zip"):
        path = os.path.join(self.tmp, name)
        with zipfile.ZipFile(path, "w") as z:
            z.writestr(member, _GEOJSON)
        return path

    def assertKept(self, path):
        self.assertTrue(os.path.normpath(path).startswith(os.path.normpath(self.root) + os.sep), f"{path} is not under the kept root")


class TestKeepFile(_Root):
    def test_the_copy_survives_the_deletion_of_the_download_and_is_named_after_the_layer(self):
        src = self.download()
        kept, reason = kd.keep_file(src, "JOR ADM1")
        os.remove(src)
        self.assertIsNone(reason)
        self.assertKept(kept)
        self.assertEqual(os.path.basename(kept), "JOR_ADM1.geojson")
        with open(kept, "rb") as fh:
            self.assertEqual(fh.read(), _GEOJSON)

    def test_a_missing_download_fails_and_the_reason_carries_no_path(self):
        kept, reason = kd.keep_file(os.path.join(self.tmp, "gone.geojson"), "x")
        self.assertIsNone(kept)
        self.assertNotIn(self.tmp, reason)

    def test_an_unwritable_root_fails_instead_of_returning_the_download(self):
        src = self.download()
        with mock.patch.object(kd.shutil, "copyfile", side_effect=PermissionError(13, "Permission denied", "/private/path")):
            kept, reason = kd.keep_file(src, "x")
        self.assertIsNone(kept)
        self.assertIn("Permission denied", reason)
        self.assertNotIn("/private/path", reason)



class TestKeptRoot(unittest.TestCase):
    """Where kept copies go: the saved project's data/00_raw/downloads, else the QGIS profile; never the OS temporary folder inside QGIS."""

    def _fake_qgis(self, home):
        core = mock.MagicMock()
        core.QgsProject.instance.return_value.homePath.return_value = home
        core.QgsApplication.qgisSettingsDirPath.return_value = os.path.join("profile", "default")
        return {"qgis": mock.MagicMock(core=core), "qgis.core": core}

    def test_a_saved_project_keeps_downloads_in_its_data_folder(self):
        with mock.patch.dict("sys.modules", self._fake_qgis(os.path.join("proj"))):
            self.assertEqual(kd.kept_downloads_root(), os.path.join("proj", "data", "00_raw", "downloads"))

    def test_an_unsaved_project_keeps_downloads_in_the_qgis_profile(self):
        with mock.patch.dict("sys.modules", self._fake_qgis("")):
            self.assertEqual(kd.kept_downloads_root(), os.path.join("profile", "default", "cartogen_ai", "data", "downloads"))


class TestKeepArchive(_Root):
    def _source(self, zip_path, member="health.geojson"):
        return "/vsizip/" + zip_path.replace("\\", "/") + "/" + member

    def test_a_normal_archive_is_unpacked_under_the_kept_root(self):
        z = self.zip_download()
        source, reason = kd.keep_archive(z, self._source(z), "health", 10 ** 9)
        os.remove(z)
        self.assertIsNone(reason)
        self.assertKept(source)
        self.assertTrue(os.path.isfile(source))

    def test_over_the_unpack_cap_the_zip_itself_is_kept_and_read_in_place(self):
        z = self.zip_download()
        source, reason = kd.keep_archive(z, self._source(z), "health", 10)
        os.remove(z)
        self.assertIsNone(reason)
        self.assertTrue(source.startswith("/vsizip/") and source.endswith("/health.geojson"))
        kept_zip = source[len("/vsizip/"):-len("/health.geojson")]
        self.assertKept(kept_zip)
        self.assertTrue(zipfile.is_zipfile(kept_zip))

    def test_a_member_that_is_not_found_keeps_the_zip_rather_than_the_download(self):
        z = self.zip_download()
        source, reason = kd.keep_archive(z, self._source(z, "missing.geojson"), "health", 10 ** 9)
        self.assertIsNone(reason)
        self.assertNotIn(z.replace("\\", "/"), source)
        self.assertKept(source[len("/vsizip/"):].rsplit("/", 1)[0])

    def test_a_broken_archive_fails(self):
        bad = self.download("tmp_dl.zip", b"not a zip")
        source, reason = kd.keep_archive(bad, self._source(bad), "x", 10 ** 9)
        self.assertIsNone(source)
        self.assertIn("archive", reason)

    def test_drop_kept_removes_an_unpacked_copy_and_a_kept_zip(self):
        z = self.zip_download()
        unpacked, _ = kd.keep_archive(z, self._source(z), "a", 10 ** 9)
        in_zip, _ = kd.keep_archive(z, self._source(z), "b", 10)
        kd.drop_kept(unpacked)
        kd.drop_kept(in_zip)
        self.assertFalse(os.path.exists(unpacked))
        self.assertFalse(os.path.exists(in_zip[len("/vsizip/"):].rsplit("/", 1)[0]))
        self.assertTrue(os.path.exists(z))      # never the caller's download


class TestReadsPath(unittest.TestCase):
    def test_direct_vsizip_and_layername_sources(self):
        self.assertTrue(kd.reads_path("/tmp/a/x.geojson", "/tmp/a/x.geojson"))
        self.assertTrue(kd.reads_path("/tmp/a/x.gpkg|layername=roads", "/tmp/a/x.gpkg"))
        self.assertTrue(kd.reads_path("/vsizip//tmp/a/x.zip/roads.shp", "/tmp/a/x.zip"))
        self.assertFalse(kd.reads_path("/kept/dl_1/x.geojson", "/tmp/a/x.geojson"))
        self.assertFalse(kd.reads_path("", "/tmp/a/x.geojson"))


class _FakeLayer:
    """Records the source a layer was opened on; valid, with that source."""
    opened: list

    def __init__(self, source, name, provider=None):
        type(self).opened.append(source)
        self._source, self._name = source, name

    def isValid(self):
        return True

    def source(self):
        return self._source

    def name(self):
        return self._name

    def setName(self, name):
        self._name = name

    def bandCount(self):
        return 1

    def dataProvider(self):
        return mock.MagicMock(subLayers=mock.MagicMock(return_value=[]))


class TestAddLayerFromPathReadsTheKeptCopy(_Root):
    def setUp(self):
        super().setUp()
        _FakeLayer.opened = []
        self.project = mock.MagicMock()
        for target, value in ((f"{_VT}.QGIS_AVAILABLE", True), (f"{_VT}.QgsProject", self.project),
                              (f"{_VT}.QgsVectorLayer", _FakeLayer), (f"{_VT}.QgsRasterLayer", _FakeLayer)):
            p = mock.patch(target, value, create=True)
            p.start()
            self.addCleanup(p.stop)

    def test_a_downloaded_geojson_is_opened_from_its_kept_copy(self):
        src = self.download()
        res = vt.add_layer_from_path(src, None, "https://example.org/data/districts.geojson")
        self.assertTrue(res.get("success"), res)
        self.assertKept(_FakeLayer.opened[-1])
        os.remove(src)                               # what the two-phase caller does next
        self.assertTrue(os.path.isfile(_FakeLayer.opened[-1]))

    def test_a_downloaded_geotiff_is_opened_from_its_kept_copy(self):
        src = self.download("tmp_dl.tif", b"II*\x00fake")
        res = vt.add_layer_from_path(src, None, "https://example.org/dem.tif")
        self.assertTrue(res.get("success"), res)
        self.assertKept(_FakeLayer.opened[-1])
        self.assertTrue(_FakeLayer.opened[-1].endswith(".tif"))

    def test_a_direct_url_call_deletes_its_temp_file_but_the_layer_keeps_its_copy(self):
        tmp = self.download("tmp_direct.geojson")
        with mock.patch(f"{_VT}._prefetch_url_to_temp", return_value=(tmp, True)):
            res = vt.add_layer_from_path("https://example.org/x.geojson")
        self.assertTrue(res.get("success"), res)
        self.assertFalse(os.path.exists(tmp))
        self.assertTrue(os.path.isfile(_FakeLayer.opened[-1]))

    def test_a_downloaded_zip_over_the_cap_reads_a_kept_zip(self):
        z = self.zip_download()
        with mock.patch.object(vt, "_MAX_UNPACKED_BYTES", 10):
            res = vt.add_layer_from_path(z, None, "https://example.org/health.zip")
        self.assertTrue(res.get("success"), res)
        self.assertTrue(_FakeLayer.opened[-1].startswith("/vsizip/"))
        self.assertNotIn(z.replace("\\", "/"), _FakeLayer.opened[-1])

    def test_when_no_copy_can_be_kept_the_tool_fails_and_adds_nothing(self):
        src = self.download()
        with mock.patch.object(kd, "keep_file", return_value=(None, "OSError: No space left on device")):
            res = vt.add_layer_from_path(src, None, "https://example.org/x.geojson")
        self.assertIn("error", res)
        self.assertIn("No space left", res["error"])
        self.project.instance.return_value.addMapLayer.assert_not_called()
        self.assertEqual(_FakeLayer.opened, [])

    def test_a_layer_that_still_reads_the_download_is_refused(self):
        src = self.download()
        with mock.patch.object(kd, "keep_file", return_value=(src, None)):     # a broken keep that hands back the download itself
            res = vt.add_layer_from_path(src, None, "https://example.org/x.geojson")
        self.assertIn("still reads the temporary download", res.get("error", ""))
        self.project.instance.return_value.addMapLayer.assert_not_called()

    def test_a_local_file_the_person_points_at_is_not_copied(self):
        src = self.download("my_districts.geojson")
        res = vt.add_layer_from_path(src)
        self.assertTrue(res.get("success"), res)
        self.assertEqual(_FakeLayer.opened[-1], src)
        self.assertFalse(os.path.exists(self.root))


class TestHumanitarianPhasesFailWhenNothingCanBeKept(_Root):
    def test_each_add_phase_returns_an_error_and_makes_no_layer(self):
        src = self.download()
        phases = [
            (ht.add_osm_layer_main_thread_phase, {"local_path": src, "layer_name": "OSM_Features"}),
            (ht.add_geoboundaries_layer_main_thread_phase, {"local_path": src, "iso3": "JOR", "admin_level": "ADM1"}),
            (ht.add_hdx_admin_boundaries_layer_main_thread_phase, {"local_path": src, "iso3": "JOR", "admin_level": "ADM1"}),
            (ht.add_building_footprints_layer_main_thread_phase, {"local_path": src, "location": "Amman"}),
        ]
        layer_cls = mock.MagicMock()
        with mock.patch.object(ht, "QGIS_AVAILABLE", True), mock.patch.object(ht, "QgsVectorLayer", layer_cls, create=True), \
                mock.patch.object(ht, "QgsProject", mock.MagicMock(), create=True), \
                mock.patch.object(kd, "keep_file", return_value=(None, "OSError: Permission denied")):
            for phase, fetch in phases:
                with self.subTest(phase=phase.__name__):
                    res = phase(fetch)
                    self.assertIn("could not be saved", res.get("error", ""))
                    self.assertFalse(res.get("success"))
        layer_cls.assert_not_called()


if __name__ == "__main__":
    unittest.main()
