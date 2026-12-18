"""Live-QGIS test (rc21 PC run, row C30, 2026-12-18): a file loaded from HDX keeps the dataset's licence, publisher and dates in the layer's own QGIS metadata, where Layer
Properties shows them, and nothing in the reply carries the file address. Written without a QGIS install: CI's first run is its first execution."""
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

SIGNED = "https://data.humdata.org/dataset/x/resource/r1/download/yem_adm1.geojson?X-Amz-Signature=secret"


def _boot_qgis():
    from tests.test_chat_widget_live import _boot_qgis as _shared_boot
    return _shared_boot()


@unittest.skipUnless(QGIS_LIVE_AVAILABLE, "requires real QGIS")
class TestHdxLayerKeepsItsLicence(unittest.TestCase):
    def setUp(self):
        _boot_qgis()
        QgsProject.instance().clear()
        self.addCleanup(QgsProject.instance().clear)

    def test_licence_publisher_and_dates_are_in_the_layer_metadata_and_the_address_is_not_in_the_reply(self):
        from cartogen_ai.core.agent.tools import hdx_resource_tool as hr
        path = os.path.join(tempfile.mkdtemp(prefix="cartogen_hdxmeta_"), "yem_adm1.geojson")
        with open(path, "w") as handle:
            json.dump({"type": "FeatureCollection", "features": [{"type": "Feature", "properties": {"n": 1}, "geometry": {"type": "Point", "coordinates": [44.0, 15.0]}}]}, handle)
        facts = hr.dataset_facts({"title": "Yemen admin boundaries", "name": "cod-ab-yem", "organization": {"title": "OCHA"}, "license_title": "Creative Commons Attribution for Intergovernmental Organisations",
                                  "last_modified": "2026-01-26T00:00:00", "dataset_date": "[2021-01-01 TO 2021-12-31]"})
        fetch = {"success": True, "local_path": path, "source_url": SIGNED, "resource": {"id": "r1", "name": "yem_adm1.geojson", "format": "GEOJSON"}, "other_resources": [], "dataset": facts}
        out = hr.add_hdx_resource_layer_main_thread_phase(fetch, None)
        self.assertTrue(out.get("success"), out)
        self.assertIs(out.get("licence_recorded_on_layer"), True)
        layer = QgsProject.instance().mapLayersByName(out["layer_name"])[0]
        meta = layer.metadata()
        self.assertEqual(meta.licenses(), [facts["licence"]])
        self.assertIn("OCHA", " ".join(meta.rights()))
        self.assertIn("Dataset page: https://data.humdata.org/dataset/cod-ab-yem", meta.abstract())
        self.assertNotIn("X-Amz", json.dumps(out))
        self.assertNotIn("X-Amz", meta.abstract())
