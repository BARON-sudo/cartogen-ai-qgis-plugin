"""R04 (merged register A03/B2, task list phase 2): tool outputs that a layer reads (WorldPop clips, Copernicus EMS products, raster-analysis
results) were written to the OS temporary folder, so a reboot or Windows Storage Sense removed them and the saved project reopened with broken
layers. They now go under the project's data folder (the QGIS profile until first save); the first save through save_project copies the profile
files into the project; a save names any layer still reading a temporary file. The QGIS half is tests/test_outputs_kept_in_the_project_live.py."""
import os
import tempfile
import unittest
from unittest.mock import patch

from cartogen_ai.core.agent.tools import _first_save as fs
from cartogen_ai.core.agent.tools import _kept_downloads as kd
from cartogen_ai.core.agent.tools import humanitarian_tools as ht


class TestSourceFile(unittest.TestCase):
    def test_plain_file(self):
        self.assertEqual(fs.source_file("/p/a.tif"), "/p/a.tif")

    def test_layername_suffix(self):
        self.assertEqual(fs.source_file("C:/p/a.gpkg|layername=roads"), "C:/p/a.gpkg")

    def test_zip_member(self):
        self.assertEqual(fs.source_file("/vsizip//p/dl_1/a.zip/roads.shp"), "/p/dl_1/a.zip")

    def test_web_and_database_sources_have_no_file(self):
        for src in ("type=xyz&url=https://tile", "https://x/y.geojson", "dbname='g' host=h"):
            self.assertEqual(fs.source_file(src), "", src)


class TestPlanMove(unittest.TestCase):
    def setUp(self):
        self.profile = os.path.join(tempfile.mkdtemp(), "cartogen_ai", "data")
        self.home = tempfile.mkdtemp()

    def test_a_download_folder_moves_whole(self):
        old_top, new_top, _, new_root = fs.plan_move(os.path.join(self.profile, "downloads", "dl_ab", "x.geojson"), self.profile, self.home)
        self.assertEqual(os.path.basename(old_top), "dl_ab")
        self.assertEqual(new_root, os.path.join(self.home, "data", "00_raw", "downloads"))
        self.assertEqual(new_top, os.path.join(new_root, "dl_ab"))

    def test_a_worldpop_clip_moves_alone(self):
        _, new_top, _, _ = fs.plan_move(os.path.join(self.profile, "worldpop", "clips", "jor_clip_1.tif"), self.profile, self.home)
        self.assertEqual(new_top, os.path.join(self.home, "data", "00_raw", "worldpop", "clips", "jor_clip_1.tif"))

    def test_an_output_goes_to_processed(self):
        _, new_top, _, _ = fs.plan_move(os.path.join(self.profile, "outputs", "out_1.tif"), self.profile, self.home)
        self.assertEqual(new_top, os.path.join(self.home, "data", "20_processed", "cartogen", "out_1.tif"))

    def test_a_file_elsewhere_is_left(self):
        self.assertIsNone(fs.plan_move("/somewhere/else.tif", self.profile, self.home))


class TestCopyItem(unittest.TestCase):
    def test_a_tif_moves_with_its_sidecar_only(self):
        src, dst = tempfile.mkdtemp(), tempfile.mkdtemp()
        for name in ("out_1.tif", "out_1.tif.aux.xml", "out_2.tif"):
            with open(os.path.join(src, name), "w") as f:
                f.write(name)
        fs._copy_item(os.path.join(src, "out_1.tif"), os.path.join(dst, "o", "out_1.tif"))
        self.assertEqual(sorted(os.listdir(os.path.join(dst, "o"))), ["out_1.tif", "out_1.tif.aux.xml"])

    def test_rewrite_handles_both_separators(self):
        self.assertEqual(fs._rewrite("C:/p/downloads/dl_1/a.gpkg|layername=x", "C:\\p\\downloads", "D:\\h\\data"),
                         "D:/h/data/dl_1/a.gpkg|layername=x")
        self.assertIsNone(fs._rewrite("/q/a.tif", "/p", "/h"))


class TestTempFolderWarning(unittest.TestCase):
    def test_in_temp_folder(self):
        tmp = tempfile.mkdtemp()
        self.assertTrue(fs.in_temp_folder(os.path.join(tmp, "a.tif"), temp_dir=os.path.dirname(tmp)))
        self.assertFalse(fs.in_temp_folder("/not/temp/a.tif", temp_dir=os.path.dirname(tmp)))
        self.assertFalse(fs.in_temp_folder("", temp_dir=tmp))

    def test_warning_names_the_layers(self):
        self.assertIsNone(fs.temp_folder_warning([]))
        text = fs.temp_folder_warning(["pop clip", "dem"])
        self.assertIn("'pop clip'", text)
        self.assertIn("restart", text)


class TestOutputFiles(unittest.TestCase):
    def test_new_output_file_goes_under_the_root(self):
        root = os.path.join(tempfile.mkdtemp(), "outputs")
        path = kd.new_output_file(".tif", root=root)
        self.assertEqual(os.path.dirname(path), root)
        self.assertTrue(path.endswith(".tif") and os.path.isfile(path))

    def test_an_unwritable_root_falls_back_to_temp(self):
        blocker = os.path.join(tempfile.mkdtemp(), "a_file")
        with open(blocker, "w") as f:
            f.write("x")
        path = kd.new_output_file(".tif", root=os.path.join(blocker, "inside"))
        self.assertTrue(fs.in_temp_folder(path))

    def test_new_output_folder(self):
        root = os.path.join(tempfile.mkdtemp(), "outputs")
        self.assertEqual(os.path.dirname(kd.new_output_folder(prefix="ems_X_", root=root)), root)

    def test_worldpop_clip_goes_to_the_cache_folder(self):
        cache = os.path.join(tempfile.mkdtemp(), "worldpop")
        path = ht._worldpop_output_file(cache, "jor_clip_")
        self.assertEqual(os.path.dirname(path), os.path.join(cache, "clips"))
        self.assertTrue(os.path.basename(path).startswith("jor_clip_"))

    def test_worldpop_without_a_cache_folder_still_gets_a_file(self):
        self.assertTrue(os.path.isfile(ht._worldpop_output_file(None, "jor_clip_")))


class TestRasterNumpyOutputFolder(unittest.TestCase):
    def test_out_dir_is_used(self):
        from cartogen_ai.core.agent.tools import raster_numpy
        root = os.path.join(tempfile.mkdtemp(), "outputs")
        self.assertEqual(os.path.dirname(raster_numpy._output_path(root)), root)

    def test_no_out_dir_keeps_the_old_temp_file(self):
        from cartogen_ai.core.agent.tools import raster_numpy
        self.assertTrue(fs.in_temp_folder(raster_numpy._output_path(None)))


class TestSaveProjectFirstSave(unittest.TestCase):
    def test_only_the_first_save_moves_files(self):
        from unittest.mock import MagicMock
        from cartogen_ai.core.agent.tools import project_tools as pt
        folder = tempfile.mkdtemp()
        for current, expect in (("", 1), (os.path.join(folder, "old.qgz"), 0)):
            instance = MagicMock()
            state = {"name": current}
            instance.fileName.side_effect = lambda s=state: s["name"]
            instance.setFileName.side_effect = lambda n, s=state: s.update(name=n)
            instance.write.return_value = True
            instance.mapLayers.return_value = {}
            with patch.object(pt, "QGIS_AVAILABLE", True), patch.object(pt, "QgsProject", create=True) as cls, \
                 patch.object(fs, "move_profile_layers_into_project", return_value=(["a"], [])) as move:
                cls.instance.return_value = instance
                res = pt.save_project(os.path.join(folder, "new.qgz"))
            self.assertEqual(move.call_count, expect, current)
            self.assertEqual("copied_into_project" in res, bool(expect))


if __name__ == "__main__":
    unittest.main()
