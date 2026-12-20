"""Live-QGIS check of the layer build of fetch_hapi_data: a result of the network phase (hand-made, no network) is joined to a boundary layer in the project, or becomes a table, points or a
funding table. Needs real qgis bindings; skips itself without them (the qgis-live-tests job runs it)."""
import unittest

from cartogen_ai.core.models.confidence import CONFIDENCE_PROPERTY_KEY

try:
    from qgis.core import QgsFeature, QgsGeometry, QgsProject, QgsVectorLayer
    LIVE = True
except ImportError:
    LIVE = False


def _boundaries(name="SDN admin1", codes=("SD01", "SD02", "SD03")):
    layer = QgsVectorLayer("Polygon?crs=EPSG:4326&field=admin1Pcode:string(10)&field=admin1Name_en:string(40)", name, "memory")
    feats = []
    for i, code in enumerate(codes):
        f = QgsFeature(layer.fields())
        f.setGeometry(QgsGeometry.fromWkt(f"POLYGON(({i} 0, {i + 1} 0, {i + 1} 1, {i} 1, {i} 0))"))
        f.setAttributes([code, f"State {code}"])
        feats.append(f)
    layer.dataProvider().addFeatures(feats)
    QgsProject.instance().addMapLayer(layer)
    return layer


def _cod_ab_boundaries(name="IRQ_ADM1_boundary_hdx", count=3):
    """The shape of an OCHA COD-AB admin 1 file as HDX serves it in 2026: adm1_pcode is the new ISO3.NNN code, adm1_srcid keeps the code HAPI uses (checked against the real Iraq file)."""
    layer = QgsVectorLayer("Polygon?crs=EPSG:4326&field=adm1_pcode:string(10)&field=adm1_name:string(40)&field=adm1_srcid:string(10)", name, "memory")
    feats = []
    for i in range(count):
        f = QgsFeature(layer.fields())
        f.setGeometry(QgsGeometry.fromWkt(f"POLYGON(({i} 0, {i + 1} 0, {i + 1} 1, {i} 1, {i} 0))"))
        f.setAttributes([f"IRQ.00{i + 1}", ["Al-Anbar", "Al-Sulaymaniyah", "Ninewa"][i], f"IQG0{i + 1}"])
        feats.append(f)
    layer.dataProvider().addFeatures(feats)
    QgsProject.instance().addMapLayer(layer)
    return layer


def _idp_result(codes=("IQG01", "IQG02", "IQG03"), names=("Al-Anbar", "Al-Sulaymaniyah", "Ninewa")):
    return _result(theme="idps", country="IRQ", label="Internally displaced people", primary="idps", areas={c: {"name": n, "idps": 1000.0 * (i + 1)} for i, (c, n) in enumerate(zip(codes, names, strict=True))})


def _result(**kw):
    base = {"success": True, "theme": "food_security", "kind": "area", "country": "SDN", "label": "Food insecurity (IPC phase 3+)", "primary": "people_ipc3plus", "requested_level": 1,
            "actual_level": 1, "rolled_up": False, "rows_read": 9, "truncated": False, "period_start": "2026-02-01", "period_end": "2026-05-31",
            "areas": {"SD01": {"name": "Khartoum", "people_ipc3plus": 100.0, "share_ipc3plus_pct": 20.0}, "SD02": {"name": "Gezira", "people_ipc3plus": 300.0, "share_ipc3plus_pct": 40.0},
                      "SD03": {"name": "Kassala", "people_ipc3plus": 200.0, "share_ipc3plus_pct": 30.0}},
            "sources": [{"dataset": "Sudan: IPC", "provider": "IPC", "data_updated": "2026-06-01", "hdx_link": "https://data.humdata.org/dataset/x"}]}
    base.update(kw)
    return base


@unittest.skipUnless(LIVE, "requires real QGIS")
class TestHapiLayerLive(unittest.TestCase):
    def setUp(self):
        from tests.test_network_units_live import _boot
        why = _boot()
        if why:
            self.skipTest(why)
        QgsProject.instance().clear()
        self.addCleanup(QgsProject.instance().clear)

    def test_area_figures_are_joined_to_the_boundary_layer_by_code_and_styled(self):
        from cartogen_ai.core.agent.tools.hapi_tools import add_hapi_layer_main_thread_phase
        _boundaries()
        res = add_hapi_layer_main_thread_phase(_result())
        self.assertTrue(res["success"], res)
        self.assertEqual((res["joined_to"], res["join_field"], res["features"]), ("SDN admin1", "admin1Pcode", 3))
        layer = QgsProject.instance().mapLayersByName(res["layer_name"])[0]
        values = {f["code"]: f["people_ipc3plus"] for f in layer.getFeatures()}
        self.assertEqual(values, {"SD01": 100.0, "SD02": 300.0, "SD03": 200.0})
        self.assertEqual(layer.renderer().type(), "graduatedSymbol")
        self.assertIn("OBSERVED", layer.customProperty(CONFIDENCE_PROPERTY_KEY))
        self.assertEqual(res["sources"][0]["dataset"], "Sudan: IPC")

    def test_the_join_falls_back_to_the_srcid_field_when_the_named_code_field_holds_another_scheme(self):
        # Haiku L4/L1 run 2026-12-20: boundary_code_field=adm1_pcode ("IRQ.001") never matched HAPI's "IQG01", so a table with no map was added.
        from cartogen_ai.core.agent.tools.hapi_tools import add_hapi_layer_main_thread_phase
        _cod_ab_boundaries()
        res = add_hapi_layer_main_thread_phase(_idp_result(), boundary_layer="IRQ_ADM1_boundary_hdx", boundary_code_field="adm1_pcode")
        self.assertEqual((res["joined_to"], res["join_field"], res["join_method"], res["areas_matched"], res["features"]), ("IRQ_ADM1_boundary_hdx", "adm1_srcid", "area code", 3, 3))
        self.assertIn("adm1_srcid", res["join_note"])
        layer = QgsProject.instance().mapLayersByName(res["layer_name"])[0]
        self.assertTrue(layer.isSpatial())
        self.assertEqual({f["code"]: f["idps"] for f in layer.getFeatures()}, {"IQG01": 1000.0, "IQG02": 2000.0, "IQG03": 3000.0})

    def test_with_no_code_scheme_in_common_the_join_is_by_name_and_says_so(self):
        from cartogen_ai.core.agent.tools.hapi_tools import add_hapi_layer_main_thread_phase
        layer = _cod_ab_boundaries()
        layer.startEditing()
        idx = layer.fields().indexOf("adm1_srcid")
        for f in layer.getFeatures():
            layer.changeAttributeValue(f.id(), idx, None)
        layer.commitChanges()
        res = add_hapi_layer_main_thread_phase(_idp_result(names=("Al Anbar", "AL-SULAYMANIYAH", "Ninewa")), boundary_layer="IRQ_ADM1_boundary_hdx", boundary_code_field="adm1_pcode")
        self.assertEqual((res["join_method"], res["join_field"], res["features"]), ("area name", "adm1_name", 3))
        self.assertIn("by NAME", res["join_note"])
        self.assertTrue(QgsProject.instance().mapLayersByName(res["layer_name"])[0].isSpatial())

    def test_a_name_join_is_refused_when_two_areas_share_a_name(self):
        from cartogen_ai.core.agent.tools.hapi_tools import add_hapi_layer_main_thread_phase
        layer = _cod_ab_boundaries()
        layer.startEditing()
        for f in layer.getFeatures():
            layer.changeAttributeValue(f.id(), layer.fields().indexOf("adm1_srcid"), None)
        layer.commitChanges()
        res = add_hapi_layer_main_thread_phase(_idp_result(names=("Ninewa", "Ninewa", "Al-Anbar")))
        self.assertIsNone(res["joined_to"])

    def test_with_no_matching_boundaries_a_table_is_added_and_the_reply_says_how_to_get_a_map(self):
        from cartogen_ai.core.agent.tools.hapi_tools import add_hapi_layer_main_thread_phase
        _boundaries("Other country", codes=("YE01", "YE02", "YE03"))
        res = add_hapi_layer_main_thread_phase(_result())
        self.assertTrue(res["success"], res)
        self.assertIsNone(res["joined_to"])
        self.assertIn("fetch_hdx_admin_boundaries", res["hint"])
        layer = QgsProject.instance().mapLayersByName(res["layer_name"])[0]
        self.assertFalse(layer.isSpatial())
        self.assertEqual(layer.featureCount(), 3)

    def test_a_rolled_up_result_is_marked_derived_and_says_so(self):
        from cartogen_ai.core.agent.tools.hapi_tools import add_hapi_layer_main_thread_phase
        _boundaries()
        res = add_hapi_layer_main_thread_phase(_result(rolled_up=True))
        self.assertIn("roll-up", res["roll_up_note"])
        self.assertIn("DERIVED", QgsProject.instance().mapLayersByName(res["layer_name"])[0].customProperty(CONFIDENCE_PROPERTY_KEY))

    def test_areas_from_different_dates_are_flagged_and_each_keeps_its_own_date(self):
        from cartogen_ai.core.agent.tools.hapi_tools import add_hapi_layer_main_thread_phase
        _boundaries()
        areas = _result()["areas"]
        areas["SD01"]["as_of"], areas["SD02"]["as_of"], areas["SD03"]["as_of"] = "2024-12-31", "2025-12-08", "2025-12-08"
        res = add_hapi_layer_main_thread_phase(_result(areas=areas))
        self.assertIn("2024-12-31 to 2025-12-08", res["mixed_dates_note"])
        dates = {f["code"]: f["period_end"] for f in QgsProject.instance().mapLayersByName(res["layer_name"])[0].getFeatures()}
        self.assertEqual(dates, {"SD01": "2024-12-31", "SD02": "2025-12-08", "SD03": "2025-12-08"})

    def test_areas_missing_from_the_boundary_layer_are_counted_not_hidden(self):
        from cartogen_ai.core.agent.tools.hapi_tools import add_hapi_layer_main_thread_phase
        _boundaries(codes=("SD01", "SD02"))
        res = add_hapi_layer_main_thread_phase(_result())
        self.assertEqual(res["features"], 2)
        self.assertIn("1 of 3 areas", res["unmatched_note"])

    def test_running_again_replaces_the_layer_and_never_the_boundaries(self):
        from cartogen_ai.core.agent.tools.hapi_tools import add_hapi_layer_main_thread_phase
        b = _boundaries()
        first = add_hapi_layer_main_thread_phase(_result())
        second = add_hapi_layer_main_thread_phase(_result())
        self.assertEqual(len(QgsProject.instance().mapLayersByName(second["layer_name"])), 1)
        self.assertEqual(first["layer_name"], second["layer_name"])
        self.assertIn(b.id(), QgsProject.instance().mapLayers())

    def test_conflict_counts_carry_the_aggregation_caution_and_acled_terms(self):
        from cartogen_ai.core.agent.tools.hapi_tools import add_hapi_layer_main_thread_phase
        _boundaries()
        res = add_hapi_layer_main_thread_phase(_result(theme="conflict_events", label="Conflict events (counts)", primary="events",
                                                       areas={"SD01": {"name": "Khartoum", "events": 5.0, "fatalities": 2.0}}))
        self.assertIn("COUNTS of reported events", res["message"])
        self.assertIn("ACLED", res["message"])

    def test_market_prices_become_points_and_funding_a_table(self):
        from cartogen_ai.core.agent.tools.hapi_tools import add_hapi_layer_main_thread_phase
        pts = add_hapi_layer_main_thread_phase({"success": True, "theme": "food_prices", "kind": "point", "country": "SDN", "label": "Food prices (markets)", "primary": "price", "rows_read": 2,
                                                "truncated": False, "period_start": "2026-10-01", "period_end": "2026-11-14", "sources": [], "commodities": ["Wheat"],
                                                "markets": [{"market": "Al Fashir", "admin1": "North Darfur", "commodity": "Wheat", "price": 82.0, "currency": "SDG", "unit": "KG",
                                                             "price_type": "Retail", "date": "2026-11-14", "lat": 13.63, "lon": 25.35, "resource_hdx_id": "r"}]})
        layer = QgsProject.instance().mapLayersByName(pts["layer_name"])[0]
        self.assertEqual((layer.featureCount(), layer.isSpatial()), (1, True))
        fund = add_hapi_layer_main_thread_phase({"success": True, "theme": "funding", "kind": "table", "country": "SDN", "label": "Appeal funding", "primary": "funding_usd", "rows_read": 1,
                                                 "truncated": False, "period_start": "2025-01-01", "period_end": "2025-12-31", "sources": [],
                                                 "table": [{"appeal": "Sudan 2025", "type": "HRP", "requirements_usd": 10.0, "funding_usd": 4.0, "funding_pct": 40.0, "year": "2025"}]})
        self.assertFalse(QgsProject.instance().mapLayersByName(fund["layer_name"])[0].isSpatial())

    def test_no_data_and_errors_pass_through_without_a_layer(self):
        from cartogen_ai.core.agent.tools.hapi_tools import add_hapi_layer_main_thread_phase
        self.assertTrue(add_hapi_layer_main_thread_phase({"success": True, "no_data": True, "message": "none"})["no_data"])
        self.assertEqual(add_hapi_layer_main_thread_phase({"error": "x"})["error"], "x")
        self.assertEqual(len(QgsProject.instance().mapLayers()), 0)


if __name__ == "__main__":
    unittest.main()
