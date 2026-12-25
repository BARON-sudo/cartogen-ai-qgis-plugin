"""R01 and R03 (1.20.0 findings register), real QGIS in the CI live job, on Linux where Baron's audit reproduced R01 natively.

R01: a layer made from a downloaded GeoJSON, GeoPackage, GeoTIFF or zip still reads all its features or pixels after the temporary download is
deleted, and after the project is saved and opened again. On 1.20.0 the tool returned success and the layer then read zero features.
R03: an expired WorldPop cache entry no longer deletes the raster its layer reads.

Written without a QGIS install here, so CI's first run is its first execution. The Windows run and a reboot are Baron's hand test."""
import os
import shutil
import tempfile
import unittest
import zipfile
from unittest import mock

from tests.test_network_units_live import QGIS_LIVE_AVAILABLE, _boot

if QGIS_LIVE_AVAILABLE:
    from qgis.core import QgsProject, QgsRasterLayer, QgsVectorLayer

_GEOJSON = ('{"type":"FeatureCollection","features":['
            '{"type":"Feature","properties":{"n":1},"geometry":{"type":"Point","coordinates":[35.9,31.9]}},'
            '{"type":"Feature","properties":{"n":2},"geometry":{"type":"Point","coordinates":[36.1,32.5]}},'
            '{"type":"Feature","properties":{"n":3},"geometry":{"type":"Point","coordinates":[35.0,29.5]}}]}')


def _count(layer):
    return sum(1 for _ in layer.getFeatures())


@unittest.skipUnless(QGIS_LIVE_AVAILABLE, "needs real qgis.core bindings")
class TestDownloadedLayersKeepTheirFile(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        why = _boot()
        if why:
            raise unittest.SkipTest(why)

    def setUp(self):
        QgsProject.instance().clear()
        self.addCleanup(QgsProject.instance().clear)
        self.tmp = tempfile.mkdtemp(prefix="cg_r01_live_")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.project_dir = os.path.join(self.tmp, "project")
        os.makedirs(self.project_dir)
        # A saved project, so kept copies go to <project>/data/00_raw/downloads, as in real use.
        self.project_file = os.path.join(self.project_dir, "r01.qgz")
        QgsProject.instance().setFileName(self.project_file)

    def _download(self, name, text=_GEOJSON):
        path = os.path.join(self.tmp, name)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
        return path

    def _add(self, local_path, url, name):
        from cartogen_ai.core.agent.tools.vector_tools import add_layer_from_path
        res = add_layer_from_path(local_path, name, url)
        self.assertTrue(res.get("success"), res)
        os.remove(local_path)                                     # what the two-phase caller does next
        layers = QgsProject.instance().mapLayersByName(res["layer_name"])
        self.assertEqual(len(layers), 1)
        return layers[0]

    def _assert_reopens(self, name, expected):
        self.assertTrue(QgsProject.instance().write(self.project_file))
        QgsProject.instance().clear()
        self.assertTrue(QgsProject.instance().read(self.project_file))
        layer = QgsProject.instance().mapLayersByName(name)[0]
        self.assertTrue(layer.isValid(), f"{name} is invalid after reopening the project")
        if expected is not None:
            self.assertEqual(_count(layer), expected)

    def test_a_downloaded_geojson_keeps_all_its_features(self):
        layer = self._add(self._download("tmp_hdx.geojson"), "https://data.humdata.org/x/jordan_health.geojson", "jordan_health")
        layer.dataProvider().reloadData()
        self.assertEqual(_count(layer), 3)
        self.assertIn(os.path.join("data", "00_raw", "downloads"), layer.source())
        self._assert_reopens("jordan_health", 3)

    def test_a_downloaded_geopackage_keeps_all_its_features(self):
        src = QgsVectorLayer(self._download("src.geojson"), "src", "ogr")
        from qgis.core import QgsCoordinateTransformContext, QgsVectorFileWriter
        options = QgsVectorFileWriter.SaveVectorOptions()
        options.driverName = "GPKG"
        gpkg = os.path.join(self.tmp, "tmp_dl.gpkg")
        err = QgsVectorFileWriter.writeAsVectorFormatV3(src, gpkg, QgsCoordinateTransformContext(), options)
        self.assertEqual(err[0], QgsVectorFileWriter.WriterError.NoError, err)
        del src
        layer = self._add(gpkg, "https://example.org/sites.gpkg", "sites")
        layer.dataProvider().reloadData()
        self.assertEqual(_count(layer), 3)
        self._assert_reopens("sites", 3)

    def test_a_downloaded_zip_over_the_unpack_cap_keeps_all_its_features(self):
        from cartogen_ai.core.agent.tools import vector_tools as vt
        zpath = os.path.join(self.tmp, "tmp_dl.zip")
        with zipfile.ZipFile(zpath, "w") as z:
            z.writestr("health.geojson", _GEOJSON)
        with mock.patch.object(vt, "_MAX_UNPACKED_BYTES", 10):
            layer = self._add(zpath, "https://example.org/health.zip", "health")
        layer.dataProvider().reloadData()
        self.assertEqual(_count(layer), 3)
        self._assert_reopens("health", 3)

    def test_a_downloaded_geotiff_still_reads_its_pixels(self):
        from osgeo import gdal
        tif = os.path.join(self.tmp, "tmp_dl.tif")
        ds = gdal.GetDriverByName("GTiff").Create(tif, 4, 4, 1, gdal.GDT_Float32)
        ds.SetGeoTransform((35.0, 0.1, 0, 32.0, 0, -0.1))
        ds.GetRasterBand(1).Fill(7.0)
        ds = None
        layer = self._add(tif, "https://example.org/dem.tif", "dem")
        self.assertIsInstance(layer, QgsRasterLayer)
        layer.dataProvider().reloadData()
        stats = layer.dataProvider().bandStatistics(1)
        self.assertAlmostEqual(stats.maximumValue, 7.0, places=3)
        self._assert_reopens("dem", None)


@unittest.skipUnless(QGIS_LIVE_AVAILABLE, "needs real qgis.core bindings")
class TestWorldpopRasterSurvivesCacheExpiry(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        why = _boot()
        if why:
            raise unittest.SkipTest(why)

    def test_the_layer_still_reads_its_raster_after_the_entry_expires(self):
        from osgeo import gdal
        from cartogen_ai.core.agent.tools import humanitarian_tools as ht
        QgsProject.instance().clear()
        self.addCleanup(QgsProject.instance().clear)
        fd, tif = tempfile.mkstemp(suffix=".tif")
        os.close(fd)
        self.addCleanup(lambda: os.path.exists(tif) and os.remove(tif))
        ds = gdal.GetDriverByName("GTiff").Create(tif, 4, 4, 1, gdal.GDT_Float32)
        ds.SetGeoTransform((44.0, 0.01, 0, 15.5, 0, -0.01))
        ds.GetRasterBand(1).Fill(12.0)
        ds = None
        fetch = {"success": True, "iso3": "YEM", "year": "2020", "local_path": tif, "layer_reads_local_path": True,
                 "clipped_to_bbox": [44.0, 15.46, 44.04, 15.5]}
        added = ht.add_worldpop_population_layer_main_thread_phase(fetch)
        self.assertTrue(added.get("success"), added)
        ht._LOOKUP_CACHE.set(("r03-live",), fetch)
        stamp, value = ht._LOOKUP_CACHE._store[("r03-live",)]
        ht._LOOKUP_CACHE._store[("r03-live",)] = (stamp - ht._LOOKUP_CACHE._ttl - 1, value)
        self.assertIsNone(ht._LOOKUP_CACHE.get(("r03-live",)))        # expired and evicted
        self.assertTrue(os.path.exists(tif))
        layer = QgsProject.instance().mapLayersByName(added["layer_name"])[0]
        layer.dataProvider().reloadData()
        self.assertAlmostEqual(layer.dataProvider().bandStatistics(1).maximumValue, 12.0, places=3)


if __name__ == "__main__":
    unittest.main()
