"""L2 to L6 (Ukraine, Syria, Iraq, Lebanon, Middle East hazard watch) driven through the chat tool path, CartogenAi._execute_tool, against the REAL services.

Same idea as tests/test_l1_yemen_chat_path_live.py: the steps are the tool calls a model makes for the prompts in L1-L6_chat_prompts.md, in order, in one project per scenario. A model's own
choices are NOT tested. Opt-in (CARTOGEN_LIVE_SCENARIOS=1) because it needs HDX, HOT's S3, HAPI, USGS, GDACS and IODA, and another organisation's outage must not fail every pull request. It skips
itself with a printed reason when HDX is unreachable, so a skip is "unverified", never "passed". Written without a local QGIS; CI's first run is its first execution."""
import json
import os
import tempfile
import unittest
from pathlib import Path
import urllib.request

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from qgis.core import QgsProject
    LIVE = True
except ImportError:
    LIVE = False


def _reachable():
    try:
        with urllib.request.urlopen("https://data.humdata.org/api/3/action/status_show", timeout=20) as r:
            return r.status == 200
    except Exception:
        return False


@unittest.skipUnless(LIVE, "requires real QGIS")
class TestL2ToL6ThroughTheChatPath(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from tests.test_chat_widget_live import _boot_qgis
        _boot_qgis()
        cls.online = os.environ.get("CARTOGEN_LIVE_SCENARIOS") == "1" and _reachable()

    def setUp(self):
        if not self.online:
            self.skipTest("opt-in (CARTOGEN_LIVE_SCENARIOS=1) or HDX unreachable: these scenarios NOT verified by this run")
        QgsProject.instance().clear()
        self.addCleanup(QgsProject.instance().clear)
        from cartogen_ai.core.agent.agent_orchestrator import CartogenAi
        self.agent = CartogenAi()

    def call(self, name, **args):
        args.pop("confirmed", None)             # the model can never confirm; the person's click does (execute_confirmed)
        res = self.agent._execute_tool(name, json.dumps(args))
        if isinstance(res, dict) and (res.get("status") == "PREVIEW_REQUIRED" or res.get("requires_confirmation")):
            res = self.agent.execute_confirmed(name, json.dumps(args))
        print(f"\n[{name}] -> {json.dumps(res, default=str)[:600]}")
        return res

    def ok(self, res):
        self.assertTrue(isinstance(res, dict) and not res.get("error"), res)
        return res

    def names(self):
        return [lyr.name() for lyr in QgsProject.instance().mapLayers().values()]

    def country_base(self, iso3, slug, min_facilities, min_areas):
        """Prompts 1 to 3 of L2 to L5: boundaries, HOT health facilities, facilities per area."""
        p = QgsProject.instance()
        self.ok(self.call("fetch_hdx_admin_boundaries", iso3=iso3, admin_level="ADM1", confirmed=True))
        bnd = next(n for n in self.names() if n.endswith("ADM1_boundary_hdx") and n.startswith(iso3))
        self.assertGreaterEqual(p.mapLayersByName(bnd)[0].featureCount(), min_areas)
        r = self.ok(self.call("load_hdx_resource", dataset=f"hotosm_{slug}_health_facilities", confirmed=True))
        fac = r.get("layer_name")
        self.assertGreater(p.mapLayersByName(fac)[0].featureCount(), min_facilities)
        out = f"{iso3}_facilities_by_adm1"
        self.ok(self.call("run_allowlisted_processing_algorithm", alg_id="native:countpointsinpolygon",
                          params={"POLYGONS": bnd, "POINTS": fac, "FIELD": "facilities"}, new_layer_name=out))
        self.ok(self.call("field_calculator", layer_name=out, new_field="fac_per_1000km2", expression='"facilities" / ($area / 1000000) * 1000', confirmed=True))
        counted = p.mapLayersByName(out)[0]
        self.assertGreater(sum(f["facilities"] for f in counted.getFeatures()), min_facilities // 2)
        self.ok(self.call("apply_humanitarian_look", layer_name=out, look="measure", field="fac_per_1000km2"))
        return bnd

    def hapi(self, theme, iso3, bnd):
        r = self.ok(self.call("fetch_hapi_data", theme=theme, country=iso3, admin_level=1, boundary_layer=bnd))
        self.assertTrue(r.get("success", True), r)
        return r

    def test_l2_ukraine(self):
        bnd = self.country_base("UKR", "ukr", 3000, 20)
        self.hapi("humanitarian_needs", "UKR", bnd)
        r = self.hapi("conflict_events", "UKR", bnd)
        self.assertIn("count", json.dumps(r, default=str).lower())
        self.ok(self.call("fetch_internet_outage_events", country="UA", days=30))

    def test_l3_syria(self):
        bnd = self.country_base("SYR", "syr", 500, 14)
        self.hapi("idps", "SYR", bnd)
        self.ok(self.call("fetch_usgs_earthquakes", bbox=[35.0, 32.0, 43.0, 38.0], days=365, min_magnitude=3.0))
        png = os.path.join(tempfile.mkdtemp(prefix="l3_"), "sitrep.png")
        self.ok(self.call("create_print_layout", title="Syria: displacement", template="sitrep", page_size="A4", page_orientation="Portrait", output_path=png,
                          output_format="png", body_text="Situation summary from the layers on the map.", sources=["OCHA COD-AB via HDX", "IOM via OCHA HAPI"], confirmed=True))
        self.assertTrue(os.path.isfile(png))

    def test_l4_iraq(self):
        bnd = self.country_base("IRQ", "irq", 300, 18)
        self.hapi("idps", "IRQ", bnd)

    def test_l5_lebanon(self):
        bnd = self.country_base("LBN", "lbn", 100, 8)
        self.hapi("food_security", "LBN", bnd)

    def test_l6_hazard_watch(self):
        bbox = [34.0, 12.0, 60.0, 42.0]
        r_quakes = self.ok(self.call("fetch_usgs_earthquakes", bbox=bbox, days=30, min_magnitude=4.5))
        self.ok(self.call("fetch_gdacs_disaster_alerts", bbox=bbox))
        path = os.path.join(tempfile.mkdtemp(prefix="l6_"), "hazards.html")
        # Prompt 3 after prompts 1 and 2: the model builds the dashboard from the layers now on the map. (generate_situation_dashboard is a different
        # tool: it fetches fires, EONET and GDACS itself and errors when none yields a layer; in the first CI run the fires fetch got HTTP 400 from FIRMS and EONET/GDACS were empty.)
        quakes = r_quakes.get("layer_name")
        self.assertTrue(quakes and QgsProject.instance().mapLayersByName(quakes), r_quakes)
        r = self.ok(self.call("generate_html_dashboard", layers=[{"layer_name": quakes}], title="Middle East hazard watch", output_path=path, basemap="none"))
        self.assertTrue(os.path.isfile(path), r)
        html = Path(path).read_text(encoding="utf-8").lower()
        for tile_host in ("tile.openstreetmap", "basemaps.cartocdn", "arcgisonline", "{z}/{x}/{y}"):
            self.assertNotIn(tile_host, html, "the dashboard asks for map tiles")


if __name__ == "__main__":
    unittest.main()
