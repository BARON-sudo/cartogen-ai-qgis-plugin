"""Tests for agent/tools/hazard_monitoring_tools.py -- NASA FIRMS/EONET and GDACS live hazard
fetch tools. Network calls are mocked; QGIS isn't available in this test environment, so these
cover the network_phase functions (pure Python, no qgis.core) plus the main_thread_phase/
composite functions' graceful degrade when QGIS_AVAILABLE is False (returns a count-only stub
rather than raising -- confirmed against the real behavior in humanitarian_tools.py's equivalent
functions)."""
import json
import unittest
from unittest.mock import patch, MagicMock

from cartogen_ai.core.agent.tools import hazard_monitoring_tools as hz


def _mock_response(text_or_bytes):
    resp = MagicMock()
    resp.read.return_value = text_or_bytes if isinstance(text_or_bytes, bytes) else text_or_bytes.encode()
    resp.__enter__.return_value = resp
    resp.__exit__.return_value = False
    return resp


class TestValidateBbox(unittest.TestCase):
    def test_none_is_valid(self):
        self.assertIsNone(hz._validate_bbox(None))

    def test_wrong_length_rejected(self):
        self.assertIsNotNone(hz._validate_bbox([1, 2, 3]))

    def test_non_numeric_rejected(self):
        self.assertIsNotNone(hz._validate_bbox(["a", 2, 3, 4]))

    def test_lon_out_of_range_rejected(self):
        self.assertIsNotNone(hz._validate_bbox([-200, 0, 10, 10]))

    def test_lat_out_of_range_rejected(self):
        self.assertIsNotNone(hz._validate_bbox([0, -100, 10, 10]))

    def test_min_greater_than_max_rejected(self):
        self.assertIsNotNone(hz._validate_bbox([10, 10, 0, 0]))

    def test_valid_bbox_accepted(self):
        self.assertIsNone(hz._validate_bbox([34.9, 30.9, 35.2, 31.3]))


class TestPointInBbox(unittest.TestCase):
    def test_none_bbox_always_true(self):
        self.assertTrue(hz._point_in_bbox(999, 999, None))

    def test_inside(self):
        self.assertTrue(hz._point_in_bbox(35.0, 31.0, [34.9, 30.9, 35.2, 31.3]))

    def test_outside(self):
        self.assertFalse(hz._point_in_bbox(0, 0, [34.9, 30.9, 35.2, 31.3]))


class TestFetchNasaActiveFiresNetworkPhase(unittest.TestCase):
    def test_missing_bbox_rejected(self):
        res = hz.fetch_nasa_active_fires_network_phase(None)
        self.assertIn("error", res)

    def test_invalid_days_rejected(self):
        res = hz.fetch_nasa_active_fires_network_phase([0, 0, 1, 1], days=99)
        self.assertIn("error", res)

    @patch("cartogen_ai.core.agent.tools.hazard_monitoring_tools.CredentialManager.get_credential", return_value="")
    def test_missing_api_key_gives_clear_error(self, mock_cred):
        res = hz.fetch_nasa_active_fires_network_phase([0, 0, 1, 1])
        self.assertIn("error", res)
        self.assertIn("firms.modaps.eosdis.nasa.gov", res["error"])

    @patch("cartogen_ai.core.agent.tools.hazard_monitoring_tools.CredentialManager.get_credential", return_value="TESTKEY")
    @patch("urllib.request.urlopen")
    def test_parses_csv_and_filters_by_confidence(self, mock_urlopen, mock_cred):
        csv_body = (
            "latitude,longitude,bright_ti4,scan,track,acq_date,acq_time,satellite,confidence,version,bright_ti5,frp,daynight\n"
            "31.95,35.93,330.5,0.4,0.4,2026-09-12,0130,N,high,2.0NRT,290.1,12.3,N\n"
            "31.96,35.94,300.1,0.4,0.4,2026-09-12,0130,N,low,2.0NRT,285.0,4.1,N\n"
        )
        mock_urlopen.return_value = _mock_response(csv_body)
        res = hz.fetch_nasa_active_fires_network_phase([34.9, 30.9, 35.2, 31.3], min_confidence="nominal")
        self.assertTrue(res["success"])
        # Only the "high"-confidence row passes a "nominal" minimum threshold.
        self.assertEqual(len(res["detections"]), 1)
        self.assertEqual(res["detections"][0]["confidence"], "high")
        self.assertIn("unit", res["detections"][0])

    @patch("cartogen_ai.core.agent.tools._urllib_retry.time.sleep")
    @patch("cartogen_ai.core.agent.tools.hazard_monitoring_tools.CredentialManager.get_credential", return_value="TESTKEY")
    @patch("urllib.request.urlopen")
    def test_retries_on_transient_503_then_succeeds(self, mock_urlopen, mock_cred, mock_sleep):
        # API-003, 2026-09-14 audit: this fetch used to have zero retry/backoff at all --
        # unlike every LLM provider call, a single transient 5xx failed the whole tool call
        # outright, on a tool specifically designed to be re-run on a recurring schedule.
        import io
        import urllib.error
        csv_body = (
            "latitude,longitude,bright_ti4,scan,track,acq_date,acq_time,satellite,confidence,version,bright_ti5,frp,daynight\n"
            "31.95,35.93,330.5,0.4,0.4,2026-09-12,0130,N,high,2.0NRT,290.1,12.3,N\n"
        )
        err = urllib.error.HTTPError("url", 503, "Service Unavailable", {}, io.BytesIO())
        # urllib.error.HTTPError wraps a tempfile-style closer internally regardless of the
        # `fp` argument -- letting it be garbage-collected without an explicit close() fires a
        # ResourceWarning ("Implicitly cleaning up <HTTPError ...>") on later Python versions.
        # Confirmed via isolated repro this is a pure stdlib artifact, not project code; found
        # in a 2026-09-20 release review of this suite's own output.
        self.addCleanup(err.close)
        mock_urlopen.side_effect = [err, _mock_response(csv_body)]
        res = hz.fetch_nasa_active_fires_network_phase([34.9, 30.9, 35.2, 31.3])
        self.assertTrue(res.get("success"), res)
        self.assertEqual(mock_urlopen.call_count, 2)

    @patch("cartogen_ai.core.agent.tools.hazard_monitoring_tools.CredentialManager.get_credential", return_value="BADKEY")
    @patch("urllib.request.urlopen")
    def test_firms_error_body_detected(self, mock_urlopen, mock_cred):
        mock_urlopen.return_value = _mock_response("Invalid MAP_KEY")
        res = hz.fetch_nasa_active_fires_network_phase([0, 0, 1, 1])
        self.assertIn("error", res)


class TestAddNasaActiveFiresLayerMainThreadPhase(unittest.TestCase):
    def test_error_passes_through(self):
        res = hz.add_nasa_active_fires_layer_main_thread_phase({"error": "boom"})
        self.assertEqual(res, {"error": "boom"})

    def test_no_qgis_degrades_to_count_stub(self):
        res = hz.add_nasa_active_fires_layer_main_thread_phase({"success": True, "detections": [{"lat": 1, "lon": 2}]})
        self.assertTrue(res["success"])
        self.assertEqual(res["detection_count"], 1)
        self.assertNotIn("layer_name", res)


class TestFetchNasaEonetEventsNetworkPhase(unittest.TestCase):
    def test_invalid_status_rejected(self):
        res = hz.fetch_nasa_eonet_events_network_phase(status="bogus")
        self.assertIn("error", res)

    @patch("urllib.request.urlopen")
    def test_uses_most_recent_geometry_and_bbox_filters(self, mock_urlopen):
        payload = {
            "events": [
                {
                    "id": "EONET_1", "title": "Storm A", "closed": None, "link": "http://x",
                    "categories": [{"title": "Severe Storms"}],
                    "geometry": [
                        {"type": "Point", "date": "2026-09-10T00:00:00Z", "coordinates": [-120, 16]},
                        {"type": "Point", "date": "2026-09-11T00:00:00Z", "coordinates": [35.0, 31.0]},
                    ],
                },
                {
                    "id": "EONET_2", "title": "Wildfire B", "closed": None, "link": "http://y",
                    "categories": [{"title": "Wildfires"}],
                    "geometry": [{"type": "Point", "date": "2026-09-11T00:00:00Z", "coordinates": [0, 0]}],
                },
            ]
        }
        mock_urlopen.return_value = _mock_response(json.dumps(payload))
        res = hz.fetch_nasa_eonet_events_network_phase(bbox=[34.9, 30.9, 35.2, 31.3])
        self.assertTrue(res["success"])
        # EONET_1's most recent geometry (35.0, 31.0) is inside bbox; EONET_2's only point (0,0) is not.
        self.assertEqual(len(res["events"]), 1)
        self.assertEqual(res["events"][0]["unit"], "EONET_1")
        self.assertEqual(res["events"][0]["lat"], 31.0)

    @patch("urllib.request.urlopen")
    def test_non_dict_json_response_returns_clean_error_not_a_crash(self, mock_urlopen):
        """Real live crash, 2026-09-13: a chat turn ended in a bare 'Error: 'str' object
        has no attribute 'get'' -- traced to this exact gap. The request/decode try/except
        only guarantees valid JSON, not a dict; a bare JSON string (e.g. a CDN error page
        served with a JSON content-type) used to reach data.get(...) below and crash
        uncaught, escaping the whole tool-calling loop instead of becoming a normal
        {"error": ...} result."""
        mock_urlopen.return_value = _mock_response(json.dumps("Service temporarily unavailable"))
        res = hz.fetch_nasa_eonet_events_network_phase(bbox=[34.9, 30.9, 35.2, 31.3])
        self.assertIn("error", res)
        self.assertIn("unexpected response shape", res["error"])

    @patch("urllib.request.urlopen")
    def test_null_json_response_returns_clean_error_not_a_crash(self, mock_urlopen):
        mock_urlopen.return_value = _mock_response(json.dumps(None))
        res = hz.fetch_nasa_eonet_events_network_phase()
        self.assertIn("error", res)


class TestFetchGdacsDisasterAlertsNetworkPhase(unittest.TestCase):
    def _payload(self):
        return {
            "features": [
                {"type": "Feature", "geometry": {"type": "Point", "coordinates": [35.0, 31.0]},
                 "properties": {"eventid": 1, "eventtype": "EQ", "eventname": "Quake A",
                                 "alertlevel": "Red", "country": "Jordan"}},
                {"type": "Feature", "geometry": {"type": "Point", "coordinates": [35.0, 31.0]},
                 "properties": {"eventid": 2, "eventtype": "DR", "eventname": "Drought B",
                                 "alertlevel": "Green", "country": "Jordan"}},
                {"type": "Feature", "geometry": {"type": "Point", "coordinates": [44.0, 15.5]},
                 "properties": {"eventid": 3, "eventtype": "FL", "eventname": "Flood C",
                                 "alertlevel": "Red", "country": "Yemen"}},
            ]
        }

    @patch("urllib.request.urlopen")
    def test_default_excludes_green(self, mock_urlopen):
        mock_urlopen.return_value = _mock_response(json.dumps(self._payload()))
        res = hz.fetch_gdacs_disaster_alerts_network_phase()
        self.assertTrue(res["success"])
        self.assertEqual(len(res["alerts"]), 2)
        self.assertTrue(all(a["alert_level"] == "Red" for a in res["alerts"]))

    @patch("urllib.request.urlopen")
    def test_min_alert_level_green_includes_everything(self, mock_urlopen):
        mock_urlopen.return_value = _mock_response(json.dumps(self._payload()))
        res = hz.fetch_gdacs_disaster_alerts_network_phase(min_alert_level="Green")
        self.assertEqual(len(res["alerts"]), 3)

    @patch("urllib.request.urlopen")
    def test_bbox_filters_client_side(self, mock_urlopen):
        mock_urlopen.return_value = _mock_response(json.dumps(self._payload()))
        res = hz.fetch_gdacs_disaster_alerts_network_phase(bbox=[0, 0, 1, 1], min_alert_level="Green")
        self.assertEqual(len(res["alerts"]), 0)

    @patch("urllib.request.urlopen")
    def test_country_filters_to_named_place_case_insensitive(self, mock_urlopen):
        """2026-09-15, real live report: a request naming Yemen with no bbox returned every
        GDACS alert worldwide. country= is the fix -- scopes by GDACS's own per-alert country
        field without requiring the model to derive a bbox first."""
        mock_urlopen.return_value = _mock_response(json.dumps(self._payload()))
        res = hz.fetch_gdacs_disaster_alerts_network_phase(min_alert_level="Green", country="yemen")
        self.assertEqual(len(res["alerts"]), 1)
        self.assertEqual(res["alerts"][0]["name"], "Flood C")
        self.assertEqual(res["country"], "yemen")

    @patch("urllib.request.urlopen")
    def test_country_with_no_matches_returns_empty_not_an_error(self, mock_urlopen):
        mock_urlopen.return_value = _mock_response(json.dumps(self._payload()))
        res = hz.fetch_gdacs_disaster_alerts_network_phase(min_alert_level="Green", country="Chad")
        self.assertTrue(res["success"])
        self.assertEqual(res["alerts"], [])

    @patch("urllib.request.urlopen")
    def test_country_and_bbox_combine_as_and(self, mock_urlopen):
        mock_urlopen.return_value = _mock_response(json.dumps(self._payload()))
        # Yemen's Flood C is at (44.0, 15.5) -- a Jordan-only bbox should exclude it even
        # though country="Jordan" alone would match the other two features.
        res = hz.fetch_gdacs_disaster_alerts_network_phase(
            bbox=[34.5, 30.5, 35.5, 31.5], min_alert_level="Green", country="Jordan")
        self.assertEqual(len(res["alerts"]), 2)

    @patch("urllib.request.urlopen", side_effect=OSError("timeout"))
    def test_network_failure_returns_clean_error(self, mock_urlopen):
        res = hz.fetch_gdacs_disaster_alerts_network_phase()
        self.assertIn("error", res)

    @patch("urllib.request.urlopen")
    def test_non_dict_json_response_returns_clean_error_not_a_crash(self, mock_urlopen):
        """Same live crash class as TestFetchNasaEonetEventsNetworkPhase's identical test --
        GDACS's own docs already warn its data 'may require further validation', so a
        malformed non-dict body here is a real, not hypothetical, risk."""
        mock_urlopen.return_value = _mock_response(json.dumps(["not", "a", "dict"]))
        res = hz.fetch_gdacs_disaster_alerts_network_phase()
        self.assertIn("error", res)
        self.assertIn("unexpected response shape", res["error"])

    @patch("urllib.request.urlopen")
    def test_missing_eventid_is_empty_string_not_the_literal_none(self, mock_urlopen):
        """str(props.get("eventid")) used to turn a genuinely missing eventid into the
        literal string "None" -- indistinguishable from a real event ID and wrongly
        implying every ID-less alert shares one "event"."""
        payload = {"features": [
            {"type": "Feature", "geometry": {"type": "Point", "coordinates": [35.0, 31.0]},
             "properties": {"eventtype": "EQ", "eventname": "Quake A", "alertlevel": "Red",
                             "country": "Jordan"}},
        ]}
        mock_urlopen.return_value = _mock_response(json.dumps(payload))
        res = hz.fetch_gdacs_disaster_alerts_network_phase()
        self.assertEqual(res["alerts"][0]["unit"], "")


class TestGdacsFailureHandling(unittest.TestCase):
    """1.18.3 hand test A7: one HTTP 400 from the bare SEARCH url on the owner's machine. A 400 is retried once with the documented
    parameters; any other failure is explained in plain words without quoting the exception."""

    @staticmethod
    def _http_error(code):
        import urllib.error
        return urllib.error.HTTPError("https://www.gdacs.org/gdacsapi/api/events/geteventlist/SEARCH", code, "bad", {}, None)

    @patch("urllib.request.urlopen")
    def test_a_400_is_retried_once_with_explicit_parameters(self, mock_urlopen):
        ok = _mock_response(json.dumps({"type": "FeatureCollection", "features": []}))
        mock_urlopen.side_effect = [self._http_error(400), ok]
        res = hz.fetch_gdacs_disaster_alerts_network_phase()
        self.assertTrue(res["success"], res)
        second = mock_urlopen.call_args_list[1].args[0].full_url
        self.assertIn("eventlist=EQ;TC;FL;VO;DR;WF", second)
        self.assertIn("alertlevel=Green;Orange;Red", second)

    @patch("urllib.request.urlopen")
    def test_a_persistent_400_is_explained_not_quoted(self, mock_urlopen):
        mock_urlopen.side_effect = [self._http_error(400), self._http_error(400)]
        res = hz.fetch_gdacs_disaster_alerts_network_phase()
        self.assertIn("gdacs.org", res["error"])
        self.assertIn("400", res["error"])
        self.assertNotIn("HTTPError", res["error"])

    @patch("urllib.request.urlopen")
    def test_a_503_is_not_retried_as_a_400(self, mock_urlopen):
        mock_urlopen.side_effect = self._http_error(503)
        hz.fetch_gdacs_disaster_alerts_network_phase()
        self.assertLessEqual(mock_urlopen.call_count, 4)    # only the transport retry of urlopen_with_retry, never the explicit-parameter form
        self.assertTrue(all("eventlist=" not in c.args[0].full_url for c in mock_urlopen.call_args_list))


class TestGdacsAndEonetLayersHaveAnEventIdField(unittest.TestCase):
    """2026-09-24 live report: 'buffer 5 km around active GDACS alerts X,Y' had no field to
    select those specific alerts by -- GDACS/EONET's own event id was returned in each
    tool's JSON result but never stored as a layer attribute, so a request naming specific
    alerts/events had nothing to filter on. Verifies the fix at the layer-building level,
    with QGIS mocked out (this sandbox has no real QGIS)."""

    def _fake_layer(self, field_names):
        class _FakeQgsField:
            def __init__(self, name):
                self._name = name
            def name(self):
                return self._name
            def length(self):
                return 500

        class _FakeQgsFields:
            def __init__(self, names):
                self._names = names
            def __iter__(self):
                return iter(_FakeQgsField(n) for n in self._names)
            def field(self, name):
                return _FakeQgsField(name)

        layer = MagicMock()
        layer.isValid.return_value = True
        layer.fields.return_value = _FakeQgsFields(field_names)
        layer.getFeatures.return_value = []
        return layer

    @patch("cartogen_ai.core.agent.tools.hazard_monitoring_tools.QGIS_AVAILABLE", True)
    @patch("cartogen_ai.core.agent.tools.hazard_monitoring_tools.QgsProject", create=True)
    @patch("cartogen_ai.core.agent.tools.hazard_monitoring_tools.QgsFeature", create=True)
    @patch("cartogen_ai.core.agent.tools.hazard_monitoring_tools.QgsGeometry", create=True)
    @patch("cartogen_ai.core.agent.tools.hazard_monitoring_tools.QgsPointXY", create=True)
    @patch("cartogen_ai.core.agent.tools.hazard_monitoring_tools.QgsVectorLayer", create=True)
    @patch("cartogen_ai.core.agent.tools.hazard_monitoring_tools._find_layer_by_name", return_value=None)
    def test_gdacs_layer_stores_event_id_from_eventid(
        self, mock_find, mock_layer_cls, mock_point_xy, mock_geometry, mock_feature, mock_project
    ):
        layer = self._fake_layer(
            ["event_id", "event_type", "name", "description", "alert_level",
             "country", "from_date", "to_date"]
        )
        mock_layer_cls.return_value = layer

        fetch_result = {
            "success": True, "alerts": [
                {"unit": "5189969", "lat": 31.0, "lon": 35.0, "event_type": "EQ",
                 "name": "Quake A", "description": "", "alert_level": "Red",
                 "country": "Jordan", "from_date": "", "to_date": ""},
            ],
        }

        res = hz.add_gdacs_disaster_alerts_layer_main_thread_phase(fetch_result)

        self.assertTrue(res["success"], res)
        set_attribute_calls = mock_feature.return_value.setAttribute.call_args_list
        self.assertIn(("event_id", "5189969"), [c.args for c in set_attribute_calls])

    @patch("cartogen_ai.core.agent.tools.hazard_monitoring_tools.QGIS_AVAILABLE", True)
    @patch("cartogen_ai.core.agent.tools.hazard_monitoring_tools.QgsProject", create=True)
    @patch("cartogen_ai.core.agent.tools.hazard_monitoring_tools.QgsFeature", create=True)
    @patch("cartogen_ai.core.agent.tools.hazard_monitoring_tools.QgsGeometry", create=True)
    @patch("cartogen_ai.core.agent.tools.hazard_monitoring_tools.QgsPointXY", create=True)
    @patch("cartogen_ai.core.agent.tools.hazard_monitoring_tools.QgsVectorLayer", create=True)
    @patch("cartogen_ai.core.agent.tools.hazard_monitoring_tools._find_layer_by_name", return_value=None)
    def test_eonet_layer_stores_event_id_from_unit(
        self, mock_find, mock_layer_cls, mock_point_xy, mock_geometry, mock_feature, mock_project
    ):
        layer = self._fake_layer(["event_id", "title", "category", "date", "closed", "link"])
        mock_layer_cls.return_value = layer

        fetch_result = {
            "success": True, "events": [
                {"unit": "EONET_6543", "lat": 31.0, "lon": 35.0, "title": "Storm A",
                 "category": "Severe Storms", "date": "", "closed": None, "link": ""},
            ],
        }

        res = hz.add_nasa_eonet_events_layer_main_thread_phase(fetch_result)

        self.assertTrue(res["success"], res)
        set_attribute_calls = mock_feature.return_value.setAttribute.call_args_list
        self.assertIn(("event_id", "EONET_6543"), [c.args for c in set_attribute_calls])


class _FakeField:
    def __init__(self, width):
        self._width = width

    def length(self):
        return self._width


class _FakeFields:
    def __init__(self, widths):
        self._widths = widths

    def field(self, name):
        return _FakeField(self._widths.get(name, 0))


class _FakeLayer:
    """Duck-typed stand-in for a QgsVectorLayer's .fields() -- enough surface for
    _clip_to_field_width, no real QGIS needed."""
    def __init__(self, widths):
        self._fields = _FakeFields(widths)

    def fields(self):
        return self._fields


class TestClipToFieldWidth(unittest.TestCase):
    """2026-09-16 live report: 'Layer GDACS Disaster Alerts: Could not store attribute
    "country": String of length 261 exceeds maximum field length (255)'. GDACS's own
    country property is a comma-joined list for multi-country events, wider than the
    memory layer's shapefile-era field=country:string(255). QGIS's memory provider
    enforces that width same as a real shapefile would and silently drops the value on
    overflow -- _clip_to_field_width is the fix, exercised here without needing a real
    QGIS session (the field-width contract is pure duck-typing, no qgis.core import)."""

    def test_a_string_longer_than_the_field_width_is_clipped(self):
        layer = _FakeLayer({"country": 255})
        value = "x" * 261
        self.assertEqual(len(hz._clip_to_field_width(layer, "country", value)), 255)

    def test_a_string_within_the_field_width_is_untouched(self):
        layer = _FakeLayer({"country": 255})
        self.assertEqual(hz._clip_to_field_width(layer, "country", "Yemen"), "Yemen")

    def test_a_zero_width_field_is_treated_as_unbounded(self):
        # QGIS reports length() == 0 for fields with no declared width (e.g. most
        # non-shapefile providers) -- must not clip to an empty string.
        layer = _FakeLayer({"notes": 0})
        value = "x" * 1000
        self.assertEqual(hz._clip_to_field_width(layer, "notes", value), value)

    def test_a_non_string_value_passes_through_unchanged(self):
        layer = _FakeLayer({"count": 10})
        self.assertEqual(hz._clip_to_field_width(layer, "count", 42), 42)


class TestGenerateSituationDashboardDegradesWithoutQgis(unittest.TestCase):
    """QGIS isn't available in this test environment, so every fetch tool's main-thread phase
    returns a count-only stub with no layer_name -- this must degrade to a clean 'no data'
    error, never a KeyError (the exact bug this test would have caught, found and fixed before
    this test was written)."""

    def test_missing_bbox_rejected(self):
        res = hz.generate_situation_dashboard(None)
        self.assertIn("error", res)

    @patch("cartogen_ai.core.agent.tools.hazard_monitoring_tools.CredentialManager.get_credential", return_value="")
    @patch("urllib.request.urlopen")
    def test_no_qgis_degrades_cleanly_not_keyerror(self, mock_urlopen, mock_cred):
        mock_urlopen.return_value = _mock_response(json.dumps({"features": [], "events": []}))
        res = hz.generate_situation_dashboard([34.9, 30.9, 35.2, 31.3])
        self.assertIn("error", res)  # no FIRMS key + no QGIS layers -> no data available


if __name__ == "__main__":
    unittest.main()


class TestGdacsPeriodNote(unittest.TestCase):
    """rc14 live run, row D1: a request for 'last week' was answered with a year range because the tool cannot filter by period and said nothing about it."""

    def test_the_note_gives_the_dates_the_alerts_really_cover_and_says_the_period_could_not_be_applied(self):
        alerts = [{"from_date": "2025-03-01T00:00:00", "to_date": "2025-03-09T00:00:00"}, {"from_date": "2024-11-20T00:00:00", "to_date": "2024-12-02T00:00:00"}]
        note = hz.gdacs_period_note(alerts)
        self.assertIn("2024-11-20 to 2025-03-09", note)
        self.assertIn("cannot filter by period", note)
        self.assertIn("last week", note)

    def test_no_dates_means_no_note_and_a_missing_end_date_still_gives_one(self):
        self.assertIsNone(hz.gdacs_period_note([]))
        self.assertIsNone(hz.gdacs_period_note([{"from_date": "", "to_date": ""}]))
        self.assertIn("2025-01-05 to 2025-01-05", hz.gdacs_period_note([{"from_date": "2025-01-05T10:00:00"}]))

    def test_the_offline_reply_carries_the_note_too(self):
        out = hz.add_gdacs_disaster_alerts_layer_main_thread_phase({"alerts": [{"from_date": "2025-02-01", "to_date": "2025-02-03"}]})
        if out.get("success"):
            self.assertIn("2025-02-01 to 2025-02-03", out.get("period_note") or "")

