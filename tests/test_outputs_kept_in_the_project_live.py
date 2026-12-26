"""R04 (merged register A03/B2), real QGIS in the CI live job:
- a layer an unsaved project read from the profile's kept-downloads folder is copied into <project>/data/00_raw/downloads at the first save
  through save_project, keeps its style and features, and the saved .qgz reopens from the copy with the profile copy gone;
- a raster-analysis result (histogram_equalization) is written under <project>/data/20_processed/cartogen, not the OS temporary folder;
- a save names a layer that still reads a file in the temporary folder.
Offline half: tests/test_r04_outputs_kept_in_the_project.py. The reboot check (Windows Storage Sense, Linux /tmp) is Baron's hand row."""
import json
import os
import shutil
import tempfile
import unittest

from tests.test_network_units_live import QGIS_LIVE_AVAILABLE, _boot

if QGIS_LIVE_AVAILABLE:
    from qgis.core import QgsApplication, QgsProject, QgsRasterLayer, QgsVectorLayer

_POINTS = {"type": "FeatureCollection", "features": [
    {"type": "Feature", "properties": {"n": i}, "geometry": {"type": "Point", "coordinates": [35.9 + i / 10, 31.9]}} for i in range(3)]}


def _write_points(path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        json.dump(_POINTS, f)


def _write_raster(path):
    from osgeo import gdal, osr
    import numpy as np
    ds = gdal.GetDriverByName("GTiff").Create(path, 20, 20, 1, gdal.GDT_Float32)
    ds.SetGeoTransform((35.0, 0.01, 0, 32.0, 0, -0.01))
    srs = osr.SpatialReference()
    srs.ImportFromEPSG(4326)
    ds.SetProjection(srs.ExportToWkt())
    ds.GetRasterBand(1).WriteArray(np.arange(400, dtype="float32").reshape(20, 20))
    ds = None


@unittest.skipUnless(QGIS_LIVE_AVAILABLE, "needs real qgis.core bindings")
class TestOutputsKeptInTheProject(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        why = _boot()
        if why:
            raise unittest.SkipTest(why)

    def setUp(self):
        QgsProject.instance().clear()
        self.addCleanup(QgsProject.instance().clear)
        self.tmp = tempfile.mkdtemp(prefix="cg_r04_")
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_first_save_moves_the_profile_download_into_the_project(self):
        from cartogen_ai.core.agent.tools.project_tools import save_project
        dl = os.path.join(QgsApplication.qgisSettingsDirPath(), "cartogen_ai", "data", "downloads", "dl_r04live")
        self.addCleanup(shutil.rmtree, dl, True)
        _write_points(os.path.join(dl, "points.geojson"))
        layer = QgsVectorLayer(os.path.join(dl, "points.geojson"), "kept points", "ogr")
        self.assertTrue(layer.isValid())
        layer.renderer().symbol().setColor(__import__("qgis.PyQt.QtGui", fromlist=["QColor"]).QColor("#123456"))
        layer.setCustomProperty("cartogen/lineage", "kept")
        QgsProject.instance().addMapLayer(layer)

        target = os.path.join(self.tmp, "proj", "jordan.qgz")
        os.makedirs(os.path.dirname(target))
        res = save_project(target)
        self.assertTrue(res.get("success"), res)
        self.assertEqual(res.get("copied_into_project"), ["kept points"])
        expected = os.path.join(self.tmp, "proj", "data", "00_raw", "downloads", "dl_r04live", "points.geojson")
        self.assertEqual(os.path.normcase(os.path.realpath(layer.source().split("|")[0])), os.path.normcase(os.path.realpath(expected)))
        self.assertTrue(layer.isValid())
        self.assertEqual(layer.featureCount(), 3)
        self.assertEqual(layer.renderer().symbol().color().name(), "#123456")
        self.assertEqual(layer.customProperty("cartogen/lineage"), "kept")

        shutil.rmtree(dl)
        reader = QgsProject()
        self.assertTrue(reader.read(target))
        reopened = reader.mapLayersByName("kept points")[0]
        self.assertTrue(reopened.isValid())
        self.assertEqual(reopened.featureCount(), 3)

    def test_a_raster_result_is_written_in_the_project_folder(self):
        from cartogen_ai.core.agent.tools.raster_tools import histogram_equalization
        project = QgsProject.instance()
        project.setFileName(os.path.join(self.tmp, "r.qgz"))
        self.assertTrue(project.write())
        src = os.path.join(self.tmp, "dem.tif")
        _write_raster(src)
        project.addMapLayer(QgsRasterLayer(src, "dem"))
        res = histogram_equalization("dem")
        self.assertTrue(res.get("success"), res)
        out = project.mapLayersByName("dem_equalized")[0].source()
        root = os.path.join(self.tmp, "data", "20_processed", "cartogen")
        self.assertEqual(os.path.normcase(os.path.realpath(os.path.dirname(out))), os.path.normcase(os.path.realpath(root)))

    def test_a_save_names_a_layer_on_a_temp_file(self):
        from cartogen_ai.core.agent.tools.project_tools import save_project
        temp_file = os.path.join(tempfile.mkdtemp(), "scratch.geojson")
        self.addCleanup(shutil.rmtree, os.path.dirname(temp_file), True)
        _write_points(temp_file)
        QgsProject.instance().addMapLayer(QgsVectorLayer(temp_file, "scratch", "ogr"))
        res = save_project(os.path.join(self.tmp, "t.qgz"))
        self.assertTrue(res.get("success"), res)
        self.assertEqual(res.get("temp_folder_layers"), ["scratch"])
        self.assertIn("'scratch'", res["temp_folder_warning"])


if __name__ == "__main__":
    unittest.main()
