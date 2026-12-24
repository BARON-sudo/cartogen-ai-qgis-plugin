"""Live-QGIS test for BUG-2026-12-24-1: a downloaded boundary layer still draws its features after its temporary download is deleted and the data source is reopened.

The docs-example runs (QGIS 4.2.2, GitHub runs 51478609259 and 51482665451) loaded "JOR_ADM1_boundary_hdx" (12 features) and minutes later a render and a print layout
drew nothing: the layer read the temporary file that the two-phase caller deletes, and once OGR reopened the source the file was gone. Here the reopen is forced with
reloadData() so the test does not depend on timing. Written without a QGIS install: CI's first run is its first execution."""
import json
import os
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from qgis.core import QgsProject
    QGIS_LIVE_AVAILABLE = True
except ImportError:
    QGIS_LIVE_AVAILABLE = False


def _boot_qgis():
    from tests.test_chat_widget_live import _boot_qgis as _shared_boot
    return _shared_boot()


def _download(n=12):
    fd, path = tempfile.mkstemp(suffix=".geojson")
    features = [{"type": "Feature", "properties": {"adm1_pcode": f"JO{i:02d}"},
                 "geometry": {"type": "Polygon", "coordinates": [[[35 + i * 0.1, 31], [35.05 + i * 0.1, 31], [35.05 + i * 0.1, 31.05], [35 + i * 0.1, 31]]]}}
                for i in range(n)]
    with os.fdopen(fd, "w") as fh:
        json.dump({"type": "FeatureCollection", "features": features}, fh)
    return path


@unittest.skipUnless(QGIS_LIVE_AVAILABLE, "requires real QGIS")
class TestDownloadedBoundaryKeepsItsFeatures(unittest.TestCase):
    def setUp(self):
        _boot_qgis()
        QgsProject.instance().clear()
        self.addCleanup(QgsProject.instance().clear)

    def _count_after_delete_and_reopen(self, phase, fetch_result, layer_name):
        out = phase(fetch_result)
        self.assertTrue(out.get("success"), out)
        os.remove(fetch_result["local_path"])          # what two_phase_tools._boundary_or_footprint_fetch does in its finally
        layer = QgsProject.instance().mapLayersByName(layer_name)[0]
        layer.dataProvider().reloadData()               # OGR reopens the source, as it does some minutes later in a session
        layer.reload()
        self.assertNotEqual(os.path.realpath(layer.source().split("|")[0]), os.path.realpath(fetch_result["local_path"]))
        return sum(1 for _ in layer.getFeatures())

    def test_hdx_admin_boundaries(self):
        from cartogen_ai.core.agent.tools import humanitarian_tools as ht
        fetch = {"local_path": _download(), "iso3": "JOR", "admin_level": "ADM1"}
        self.assertEqual(self._count_after_delete_and_reopen(ht.add_hdx_admin_boundaries_layer_main_thread_phase, fetch, "JOR_ADM1_boundary_hdx"), 12)

    def test_geoboundaries(self):
        from cartogen_ai.core.agent.tools import humanitarian_tools as ht
        fetch = {"local_path": _download(), "iso3": "JOR", "admin_level": "ADM1"}
        self.assertEqual(self._count_after_delete_and_reopen(ht.add_geoboundaries_layer_main_thread_phase, fetch, "JOR_ADM1_boundary"), 12)


if __name__ == "__main__":
    unittest.main()
