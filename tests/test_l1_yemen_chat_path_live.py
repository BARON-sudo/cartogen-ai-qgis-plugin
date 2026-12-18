"""L1 (Yemen food insecurity, rainfall, situation report) driven through the chat tool path, CartogenAi._execute_tool, against the REAL services (HDX, HOT, HAPI).

Why: on 2026-12-18 Alaa hit four failures typing L1 into the chat (zipped HOT export, duplicate-fid GPKG export, WorldPop year with no file, loop guard on provenance re-reads;
PRs 854-857). tools/crisis_scenarios.py runs the same data through the plugin's phases directly, so it never exercised the dispatcher. This runs the six L1 steps as the tool
calls a model makes, in order, in one project. A model's own choices are NOT tested (the arguments are the obvious ones). Needs real qgis.core AND network: it skips itself if
HDX is unreachable, and the reason is printed, so a skip is "unverified", never "passed". Written without a local QGIS; CI's first run is its first execution."""
import json
import os
import unittest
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
class TestL1ThroughTheChatPath(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from tests.test_chat_widget_live import _boot_qgis
        _boot_qgis()
        # Opt-in: it needs three outside services (HDX, HOT's S3, HAPI), so another organisation's outage must not fail every pull request. Run with CARTOGEN_L1_LIVE=1 (it passed in CI on 2026-12-18, PR 858).
        cls.online = os.environ.get("CARTOGEN_L1_LIVE") == "1" and _reachable()

    def setUp(self):
        if not self.online:
            self.skipTest("opt-in (CARTOGEN_L1_LIVE=1) or HDX unreachable: L1 NOT verified by this run")
        QgsProject.instance().clear()
        self.addCleanup(QgsProject.instance().clear)

    def call(self, agent, name, **args):
        args.pop("confirmed", None)             # the model can never confirm; the person's click does (execute_confirmed)
        res = agent._execute_tool(name, json.dumps(args))
        if isinstance(res, dict) and (res.get("status") == "PREVIEW_REQUIRED" or res.get("requires_confirmation")):
            print(f"\n[L1] {name} asked the person to confirm; confirming as a click would")
            res = agent.execute_confirmed(name, json.dumps(args))
        print(f"\n[L1] {name} -> {json.dumps(res, default=str)[:700]}")
        return res

    def test_the_six_steps(self):
        import tempfile
        from cartogen_ai.core.agent.agent_orchestrator import CartogenAi
        agent = CartogenAi()
        out = tempfile.mkdtemp(prefix="l1_")
        p = QgsProject.instance()
        names = lambda: [lyr.name() for lyr in p.mapLayers().values()]  # noqa: E731

        r = self.call(agent, "fetch_hdx_admin_boundaries", iso3="YEM", admin_level="ADM1", confirmed=True)
        self.assertTrue(isinstance(r, dict) and r.get("success"), r)
        bnd = next(n for n in names() if n.endswith("ADM1_boundary_hdx"))
        self.assertEqual(p.mapLayersByName(bnd)[0].featureCount(), 22)

        r = self.call(agent, "load_hdx_resource", dataset="hotosm_yem_health_facilities", confirmed=True)
        self.assertTrue(isinstance(r, dict) and r.get("success"), r)
        fac = r.get("layer_name")
        fl, bl = p.mapLayersByName(fac)[0], p.mapLayersByName(bnd)[0]
        from qgis.core import QgsWkbTypes
        print("[L1] facility layer: geom", QgsWkbTypes.displayString(fl.wkbType()), "n", fl.featureCount(), "crs", fl.crs().authid(), "extent", fl.extent().toString(2),
              "| boundary: geom", QgsWkbTypes.displayString(bl.wkbType()), "n", bl.featureCount(), "crs", bl.crs().authid(), "extent", bl.extent().toString(2))
        self.assertGreater(p.mapLayersByName(fac)[0].featureCount(), 1000)

        import processing
        raw = processing.run("native:countpointsinpolygon", {"POLYGONS": bl, "POINTS": fl, "FIELD": "n", "OUTPUT": "memory:"})["OUTPUT"]
        print("[L1] direct count on the raw layers:", sorted(f["n"] for f in raw.getFeatures()), "| invalid boundary parts:", sum(1 for f in bl.getFeatures() if not f.geometry().isGeosValid()),
              "| fields of the facility layer:", [f.name() for f in fl.fields()][:8], "| first point:", next(fl.getFeatures()).geometry().asWkt(4))
        fixed = processing.run("native:fixgeometries", {"INPUT": bl, "METHOD": 1, "OUTPUT": "memory:"})["OUTPUT"]
        fx = processing.run("native:countpointsinpolygon", {"POLYGONS": fixed, "POINTS": fl, "FIELD": "n", "OUTPUT": "memory:"})["OUTPUT"]
        print("[L1] direct count after fixgeometries:", sorted(f["n"] for f in fx.getFeatures()))
        r = self.call(agent, "run_allowlisted_processing_algorithm", alg_id="native:countpointsinpolygon",
                      params={"POLYGONS": bnd, "POINTS": fac, "FIELD": "facilities"}, new_layer_name="YEM_facilities_by_adm1")
        self.assertTrue(isinstance(r, dict) and not r.get("error"), r)
        r = self.call(agent, "field_calculator", layer_name="YEM_facilities_by_adm1", new_field="fac_per_1000km2",
                      expression='"facilities" / ($area / 1000000) * 1000', confirmed=True)
        self.assertTrue(isinstance(r, dict) and not r.get("error"), r)
        dens = p.mapLayersByName("YEM_facilities_by_adm1")[0]
        vals = sorted((f["facilities"], f["fac_per_1000km2"]) for f in dens.getFeatures())
        print("[L1] (count, density) per governorate:", vals, "ellipsoid:", p.ellipsoid())
        self.assertGreater(sum(v[0] for v in vals), 1000)
        self.assertTrue(any(v[1] and v[1] > 0 for v in vals), "the density field is all zero or empty")
        r = self.call(agent, "apply_humanitarian_look", layer_name="YEM_facilities_by_adm1", look="measure", field="fac_per_1000km2")
        self.assertTrue(isinstance(r, dict) and r.get("success"), r)

        r = self.call(agent, "fetch_hapi_data", theme="food_security", country="YEM", admin_level=1, boundary_layer=bnd)
        self.assertTrue(isinstance(r, dict) and not r.get("error"), r)
        r2 = self.call(agent, "fetch_hapi_data", theme="rainfall", country="YEM", admin_level=1, boundary_layer=bnd)
        self.assertTrue(isinstance(r2, dict) and not r2.get("error"), r2)

        png = os.path.join(out, "sitrep.png")
        r = self.call(agent, "create_print_layout", title="Yemen: food insecurity", template="sitrep", page_size="A4", page_orientation="Portrait",
                      output_path=png, output_format="png", body_text="Situation summary from the layers on the map.",
                      sources=["OCHA COD-AB (CC BY-IGO) via HDX", "IPC via OCHA HAPI"], confirmed=True)
        self.assertTrue(isinstance(r, dict) and not r.get("error"), r)
        self.assertTrue(os.path.isfile(png), r)
        print("[L1] layers:", names())
