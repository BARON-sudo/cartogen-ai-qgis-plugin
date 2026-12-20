"""fetch_hapi_data (OCHA HAPI), pure part: request checks, paging, row choice and aggregation, availability and sources. Rows are in HAPI's real shape (read from the live API on 2026-12-05, Sudan);
no network. The traps these tests pin are the ones that double-count people: overlapping admin levels, several IPC types and phases, several age bands and genders, several operations."""
import unittest
from datetime import date

from cartogen_ai.core.agent.tools import hapi_tools as h


def row(**kw):
    base = {"location_code": "SDN", "admin1_code": "SD01", "admin1_name": "Khartoum", "admin2_code": "SD01001", "admin2_name": "Jebel Awlia", "admin_level": 2,
            "resource_hdx_id": "res-1", "reference_period_start": "2024-01-01T00:00:00", "reference_period_end": "2024-12-31T23:59:59"}
    base.update(kw)
    return base


class TestValidate(unittest.TestCase):
    def test_a_good_request_gets_the_default_window_for_conflict_and_none_for_population(self):
        c, e = h.validate_request("Conflict_Events", "sdn", 1, today=date(2026, 12, 5))
        self.assertIsNone(e)
        self.assertEqual((c["theme"], c["country"], c["start_date"]), ("conflict_events", "SDN", "2025-12-05"))
        self.assertIsNone(h.validate_request("population", "SDN", 1)[0]["start_date"])

    def test_bad_input_is_refused_in_plain_words(self):
        self.assertIn("theme must be one of", h.validate_request("weather", "SDN")[1])
        self.assertIn("three-letter", h.validate_request("population", "Sudan")[1])
        self.assertIn("1 or 2", h.validate_request("population", "SDN", 3)[1])
        self.assertIn("2026-03-31", h.validate_request("population", "SDN", 1, start_date="March")[1])

    def test_the_url_always_carries_the_app_identifier_and_drops_empty_parameters(self):
        url = h.build_url("coordination-context/funding", {"location_code": "SDN", "start_date": None, "limit": 10})
        self.assertIn("app_identifier=", url)
        self.assertIn("location_code=SDN", url)
        self.assertNotIn("start_date", url)
        self.assertNotIn("@", url)                                            # the generic identifier is base64, never a readable address


class TestPaging(unittest.TestCase):
    def test_pages_are_read_until_a_short_one_and_a_cap_truncates(self):
        pages = [{"data": [{"i": i} for i in range(h.PAGE_SIZE)]}, {"data": [{"i": 1}] * 7}]
        calls = []

        def fetch(url):
            calls.append(url)
            return pages[len(calls) - 1]
        rows, truncated = h.fetch_rows("x", {}, fetch=fetch)
        self.assertEqual((len(rows), truncated, len(calls)), (h.PAGE_SIZE + 7, False, 2))
        self.assertIn("offset=5000", calls[1])
        full = lambda url: {"data": [{}] * h.PAGE_SIZE}                       # noqa: E731
        rows, truncated = h.fetch_rows("x", {}, max_rows=12000, fetch=full)
        self.assertEqual((len(rows), truncated), (12000, True))

    def test_an_answer_in_an_unknown_shape_is_an_error_not_an_empty_result(self):
        with self.assertRaises(h.HapiError):
            h.fetch_rows("x", {}, fetch=lambda url: {"detail": "nope"})


class TestPickLevel(unittest.TestCase):
    def test_level_two_rows_are_rolled_up_for_a_level_one_request(self):
        rows = [row(admin_level=2), row(admin_level=2, admin2_code="SD01002")]
        picked, level, rolled = h.pick_level(rows, 1)
        self.assertEqual((len(picked), level, rolled), (2, 1, True))

    def test_rows_at_both_levels_use_only_the_requested_one_so_nothing_is_counted_twice(self):
        rows = [row(admin_level=1, admin2_code=None), row(admin_level=2)]
        picked, level, rolled = h.pick_level(rows, 1)
        self.assertEqual((len(picked), level, rolled, picked[0]["admin_level"]), (1, 1, False, 1))

    def test_a_district_request_with_only_state_rows_is_answered_at_state_level(self):
        self.assertEqual(h.pick_level([row(admin_level=1)], 2)[1:], (1, False))


    def test_an_area_published_only_at_district_level_is_rolled_up_and_not_dropped_beside_areas_with_their_own_rows(self):
        # live Ethiopia 2026-12-05: 3 of 9 admin 1 areas had level-2 rows only; the first version dropped them
        rows = [row(admin_level=1, admin2_code=None, admin1_code="ET01", admin1_name="Tigray"), row(admin_level=2, admin1_code="ET01", admin2_code="ET0101"),
                row(admin_level=2, admin1_code="ET07", admin1_name="Somali", admin2_code="ET0701"), row(admin_level=2, admin1_code="ET07", admin1_name="Somali", admin2_code="ET0702")]
        picked, level, rolled = h.pick_level(rows, 1)
        self.assertEqual((level, rolled, sorted({r["admin1_code"] for r in picked})), (1, True, ["ET01", "ET07"]))
        self.assertEqual(sum(1 for r in picked if r["admin1_code"] == "ET01"), 1)          # ET01 uses its own level-1 row, not also its district
        self.assertEqual(sum(1 for r in picked if r["admin1_code"] == "ET07"), 2)

    def test_the_summary_names_which_areas_were_rolled_up_and_which_are_the_sources_own(self):
        rows = [row(gender="all", age_range="all", population=10, admin_level=1, admin2_code=None, admin1_code="ET01"),
                row(gender="all", age_range="all", population=3, admin_level=2, admin1_code="ET07", admin2_code="ET0701"),
                row(gender="all", age_range="all", population=4, admin_level=2, admin1_code="ET07", admin2_code="ET0702")]
        areas, meta = h.summarise_areas("population", rows, 1)
        self.assertEqual((areas["ET01"]["population"], areas["ET07"]["population"]), (10, 7))
        self.assertEqual((meta["rolled_up"], meta["rolled_up_areas"]), (True, ["ET07"]))


class TestAggregation(unittest.TestCase):
    def test_population_uses_the_all_genders_rows_and_the_latest_year_and_sums_the_age_bands_once(self):
        rows = [row(gender=g, age_range=a, population=p, reference_period_start=y + "-01-01T00:00:00")
                for g, a, p, y in (("all", "0-4", 100, "2024"), ("all", "5-9", 50, "2024"), ("f", "0-4", 49, "2024"), ("m", "0-4", 51, "2024"), ("all", "0-4", 900, "2023"))]
        areas, meta = h.summarise_areas("population", rows, 2)
        self.assertEqual(areas["SD01001"]["population"], 150)
        self.assertEqual(meta["period_start"], "2024-01-01")

    def test_each_area_keeps_its_own_date_when_the_source_assessed_areas_in_different_years(self):
        rows = [row(gender="all", age_range="all", population=1, reference_period_start="2024-01-01T00:00:00", reference_period_end="2024-12-31T00:00:00"),
                row(admin1_code="SD02", admin2_code="SD02001", gender="all", age_range="all", population=2, reference_period_start="2025-01-01T00:00:00", reference_period_end="2025-12-08T00:00:00")]
        areas, _ = h.summarise_areas("population", rows, 1)
        self.assertEqual((areas["SD01"]["as_of"], areas["SD02"]["as_of"]), ("2024-12-31", "2025-12-08"))

    def test_food_security_takes_the_current_analysis_and_phase_3_plus_not_the_sum_of_phases(self):
        def r(phase, ipc_type, n):
            return row(ipc_phase=phase, ipc_type=ipc_type, population_in_phase=n, reference_period_end="2026-05-31T00:00:00")
        rows = [r("1", "current", 600), r("2", "current", 200), r("3", "current", 100), r("4", "current", 80), r("5", "current", 20), r("3+", "current", 200), r("3+", "first projection", 999)]
        areas, _ = h.summarise_areas("food_security", rows, 2)
        v = areas["SD01001"]
        self.assertEqual((v["people_ipc3plus"], v["people_analysed"], v["share_ipc3plus_pct"], v["ipc_type"]), (200, 1000, 20.0, "current"))

    def test_conflict_counts_sum_over_event_types_and_months_and_roll_up_to_the_state(self):
        rows = [row(events=3, fatalities=5, event_type="political_violence"), row(events=2, fatalities=0, event_type="demonstration"),
                row(admin2_code="SD01002", events=4, fatalities=1, event_type="political_violence")]
        areas, meta = h.summarise_areas("conflict_events", rows, 1)
        self.assertEqual((areas["SD01"]["events"], areas["SD01"]["fatalities"], meta["rolled_up"]), (9, 6, True))

    def test_displaced_people_are_the_largest_operation_not_the_sum_of_overlapping_operations(self):
        rows = [row(operation="Armed Clashes (Overview)", population=1000, reference_period_end="2026-09-30T00:00:00"),
                row(operation="Armed Clashes", population=900, reference_period_end="2026-09-30T00:00:00"),
                row(operation="Old round", population=5000, reference_period_end="2025-01-31T00:00:00")]
        self.assertEqual(h.summarise_areas("idps", rows, 2)[0]["SD01001"]["idps"], 1000)

    def test_people_in_need_use_the_total_row_and_never_add_the_breakdowns_to_it(self):
        # live Sudan 2026-12-05: 'total' 5.73M beside Male 2.88M, Female 2.85M, Adult, Children ... summed to 12.3M in a state of 5.4M
        base = {"population_status": "INN", "reference_period_start": "2025-01-01T00:00:00", "sector_code": "Intersectoral"}
        rows = [row(category="total", population=700, **base), row(category="Male", population=350, **base), row(category="Female", population=350, **base),
                row(category="Adult", population=300, **base), row(category="total", population=999, **dict(base, population_status="TGT"))]
        v = h.summarise_areas("humanitarian_needs", rows, 2)[0]["SD01001"]
        self.assertEqual(v["people_in_need"], 700)
        self.assertNotIn("lower_bound", v)

    def test_with_no_total_row_the_largest_breakdown_is_used_and_marked_a_lower_bound(self):
        base = {"population_status": "INN", "reference_period_start": "2025-01-01T00:00:00", "sector_code": "Intersectoral"}
        rows = [row(category="Male", population=350, **base), row(category="Female", population=380, **base), row(category="Adult", population=300, **base)]
        v = h.summarise_areas("humanitarian_needs", rows, 2)[0]["SD01001"]
        self.assertEqual((v["people_in_need"], v["lower_bound"]), (380, 1.0))

    def test_presence_counts_each_organisation_once_per_area_even_over_several_sectors_and_districts(self):
        rows = [row(org_acronym="WFP", sector_code="FSC"), row(org_acronym="WFP", sector_code="NUT"), row(org_acronym="IRC", sector_code="NUT"),
                row(admin2_code="SD01002", org_acronym="WFP", sector_code="FSC")]
        v = h.summarise_areas("operational_presence", rows, 1)[0]["SD01"]
        self.assertEqual((v["organisations"], v["sectors"]), (2, 2))

    def test_rainfall_uses_the_latest_dekad_and_averages_districts_and_never_adds_them(self):
        rows = [row(aggregation_period="dekad", rainfall=10.0, rainfall_anomaly_pct=100.0, rainfall_long_term_average=10.0, reference_period_end="2026-11-10T00:00:00"),
                row(admin2_code="SD01002", aggregation_period="dekad", rainfall=0.0, rainfall_anomaly_pct=50.0, rainfall_long_term_average=0.0, reference_period_end="2026-11-10T00:00:00"),
                row(aggregation_period="dekad", rainfall=99.0, rainfall_anomaly_pct=999.0, rainfall_long_term_average=1.0, reference_period_end="2026-10-31T00:00:00"),
                row(aggregation_period="3-month", rainfall=77.0, rainfall_anomaly_pct=777.0, rainfall_long_term_average=1.0, reference_period_end="2026-11-10T00:00:00")]
        v = h.summarise_areas("rainfall", rows, 1)[0]["SD01"]
        self.assertEqual((v["rainfall_anomaly_pct"], v["rainfall_mm"]), (75.0, 5.0))

    def test_prices_keep_the_latest_retail_row_per_market_and_commodity_and_filter_by_commodity(self):
        base = {"market_code": "1", "market_name": "Al Fashir", "commodity_name": "Wheat", "lat": 13.6, "lon": 25.3, "currency_code": "SDG", "unit": "KG"}
        rows = [dict(row(), **base, price=80, price_type="Retail", reference_period_end="2026-10-31T00:00:00"), dict(row(), **base, price=82, price_type="Retail", reference_period_end="2026-11-14T00:00:00"),
                dict(row(), **base, price=60, price_type="Wholesale", reference_period_end="2026-11-30T00:00:00"), dict(row(), **dict(base, commodity_name="Salt"), price=5, price_type="Retail")]
        markets, meta = h.summarise_prices(rows, "wheat")
        self.assertEqual([(m["commodity"], m["price"]) for m in markets], [("Wheat", 82.0)])
        self.assertIn("Salt", meta["commodities"])
        self.assertEqual(len(h.summarise_prices(rows)[0]), 2)


class TestNetworkPhase(unittest.TestCase):
    def _fetch(self, available=True, rows=None, sources=True):
        def fetch(url):
            if "data-availability" in url:
                if "category=" in url:
                    return {"data": [{"category": "x"}] if available else []}
                return {"data": [{"subcategory": "baseline-population"}, {"subcategory": "funding"}]}
            if "metadata/resource" in url:
                return {"data": [{"dataset_hdx_id": "d1", "dataset_hdx_title": "Sudan Population", "update_date": "2026-01-02T00:00:00", "dataset_hdx_provider_name": "UNFPA"}]} if sources else {"data": []}
            if "metadata/dataset" in url:
                return {"data": [{"hdx_link": "https://data.humdata.org/dataset/d1", "hdx_provider_name": "UNFPA"}]}
            return {"data": rows if rows is not None else [row(gender="all", age_range="all", population=10)]}
        return fetch

    def test_a_theme_hapi_does_not_hold_says_so_and_names_what_it_does_hold(self):
        r = h.network_phase_with(self._fetch(available=False), "conflict_events", "SDN")
        self.assertTrue(r["no_data"])
        self.assertIn("baseline-population", r["message"])
        self.assertIn("do not substitute", r["message"])

    def test_rainfall_is_looked_up_under_the_name_hapi_lists_it_by(self):
        seen = []

        def fetch(url):
            seen.append(url)
            return {"data": [{"category": "climate"}]} if "data-availability" in url else {"data": []}
        h.network_phase_with(fetch, "rainfall", "SDN")
        self.assertIn("subcategory=hazards-rainfall", seen[0])

    def test_the_big_series_are_filtered_on_the_server_so_they_stay_under_the_row_cap(self):
        seen = []

        def fetch(url):
            seen.append(url)
            return {"data": [{"x": 1}]} if "data-availability" in url else {"data": []}
        h.network_phase_with(fetch, "humanitarian_needs", "SDN")
        data_url = next(u for u in seen if "affected-people/humanitarian-needs?" in u)
        self.assertIn("sector_code=Intersectoral", data_url)
        self.assertIn("population_status=INN", data_url)

    def test_a_good_fetch_returns_areas_the_period_and_named_sources(self):
        r = h.network_phase_with(self._fetch(), "population", "SDN", 2)
        self.assertTrue(r["success"])
        self.assertEqual(r["areas"]["SD01001"]["population"], 10)
        self.assertEqual(r["sources"][0]["dataset"], "Sudan Population")
        self.assertEqual(r["sources"][0]["hdx_link"], "https://data.humdata.org/dataset/d1")

    def test_an_empty_answer_is_a_plain_no_data_not_a_layer(self):
        r = h.network_phase_with(self._fetch(rows=[]), "population", "SDN")
        self.assertTrue(r["no_data"])

    def test_a_failing_lookup_of_sources_loses_the_source_line_not_the_data(self):
        r = h.network_phase_with(self._fetch(sources=False), "population", "SDN", 2)
        self.assertTrue(r["success"])
        self.assertEqual(r["sources"], [])

    def test_a_network_error_comes_back_as_a_plain_error(self):
        def boom(url):
            raise h.HapiError("HAPI answered HTTP 500.")
        self.assertEqual(h.network_phase_with(boom, "population", "SDN")["error"], "HAPI answered HTTP 500.")


class TestBoundaryMatching(unittest.TestCase):
    """The pure half of the boundary join. Real data behind it (2026-12-20): the OCHA COD-AB Iraq admin 1 file has adm1_pcode IRQ.001 and adm1_srcid IQG01, and HAPI says IQG01."""

    def test_names_compare_without_accents_case_or_punctuation(self):
        self.assertEqual(h.fold_name("Al-Sulaymaniyah"), h.fold_name("AL SULAYMANIYAH"))
        self.assertEqual(h.fold_name("Hamdâniya"), h.fold_name("hamdaniya"))
        self.assertEqual(h.fold_name(None), "")

    def test_the_field_holding_the_most_codes_wins_and_a_listed_first_field_wins_a_tie(self):
        wanted = {"IQG01", "IQG02", "IQG03"}
        fields = [("layer", "adm1_pcode", {"IRQ.001", "IRQ.002", "IRQ.003"}), ("layer", "adm1_srcid", {"IQG01", "IQG02", "IQG03"}), ("layer", "other", {"IQG01"})]
        self.assertEqual(h.best_field_match(fields, wanted), ("layer", "adm1_srcid", 3))
        tie = [("layer", "first", {"IQG01"}), ("layer", "second", {"IQG01"})]
        self.assertEqual(h.best_field_match(tie, wanted), ("layer", "first", 1))
        self.assertEqual(h.best_field_match([], wanted), (None, None, 0))

    def test_names_are_matched_folded(self):
        fields = [("layer", "adm1_name", {"Al-Anbar", "Ninewa"})]
        self.assertEqual(h.best_field_match(fields, ["Al Anbar", "NINEWA", "Duhok"], fold=True), ("layer", "adm1_name", 2))


if __name__ == "__main__":
    unittest.main()
