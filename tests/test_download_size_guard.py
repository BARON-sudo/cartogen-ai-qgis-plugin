"""rc7 smoke test F22: the other fetch tools (geoBoundaries, HDX, building footprints) ask before a large download.

The rule (RM-C option B, 2026-11-23): a server-reported size above the user's threshold stops the tool with an Apply card, and only the
person's Apply (confirmed=True) proceeds. The model cannot approve: the schema no longer offers allow_large_download and `confirmed` was never
offered. No reported size is not blocked."""
import unittest
from unittest.mock import MagicMock, patch

from cartogen_ai.core.agent.tools import humanitarian_tools as ht

MB = 1_000_000


class TestLargeDownloadGate(unittest.TestCase):
    def test_under_threshold_goes_ahead(self):
        self.assertIsNone(ht.large_download_gate("x", 10 * MB, 50 * MB, False))

    def test_over_threshold_returns_an_apply_card_with_size_source_licence_and_the_confirmed_call(self):
        card = ht.large_download_gate("The YEM ADM2 boundary file", 120 * MB, 50 * MB, False, "fetch_geoboundaries", {"iso3": "YEM", "admin_level": "ADM2"})
        self.assertEqual(card["status"], "PREVIEW_REQUIRED")
        self.assertIn("120 MB", card["rationale"])
        self.assertIn("geoBoundaries", card["rationale"])          # the source record's name
        self.assertIn("CC BY", card["rationale"])                  # and its licence, on the same card
        self.assertEqual(card["arguments"], {"iso3": "YEM", "admin_level": "ADM2", "confirmed": True})
        self.assertEqual((card["tool_name"], card["size_mb"], card["is_destructive"], card["requires_user_decision"]), ("fetch_geoboundaries", 120.0, False, True))
        self.assertNotIn("error", card)

    def test_opt_in_goes_ahead(self):
        self.assertIsNone(ht.large_download_gate("x", 120 * MB, 50 * MB, True))

    def test_unknown_size_is_not_blocked(self):
        self.assertIsNone(ht.large_download_gate("x", None, 50 * MB, False))
        self.assertIsNone(ht.large_download_gate("x", 0, 50 * MB, False))


class TestCheckDownloadSize(unittest.TestCase):
    def test_sizes_are_summed_across_urls(self):
        with patch.object(ht, "_content_length", side_effect=[30 * MB, 40 * MB]), \
             patch.object(ht, "_ask_threshold_bytes", return_value=50 * MB):
            card = ht.check_download_size("tiles", ["a", "b"], tool="fetch_building_footprints", arguments={"country_name": "Yemen", "bbox": [1, 2, 3, 4]})
        self.assertEqual(card["size_mb"], 70.0)
        self.assertEqual(card["arguments"]["bbox"], [1, 2, 3, 4])

    def test_opt_in_skips_the_probe_entirely(self):
        with patch.object(ht, "_content_length") as probe:
            self.assertIsNone(ht.check_download_size("tiles", ["a"], allow_large_download=True))
        probe.assert_not_called()

    def test_a_failed_probe_does_not_block(self):
        with patch.object(ht, "_content_length", return_value=None), \
             patch.object(ht, "_ask_threshold_bytes", return_value=50 * MB):
            self.assertIsNone(ht.check_download_size("tiles", ["a"]))


class TestGeoBoundariesAsksBeforeDownloading(unittest.TestCase):
    def test_a_large_geojson_is_not_downloaded_without_confirmation(self):
        api = b'{"gjDownloadURL": "https://example.invalid/big.geojson", "boundaryName": "Yemen"}'

        class _Resp:
            def __init__(self, body): self.body = body
            def read(self, amt=-1): return self.body
            def __enter__(self): return self
            def __exit__(self, *a): return False

        ht._LOOKUP_CACHE.clear() if hasattr(ht._LOOKUP_CACHE, "clear") else None
        with patch.object(ht.urllib.request, "urlopen", return_value=_Resp(api)), \
             patch.object(ht, "_is_safe_url", return_value=None), \
             patch.object(ht, "_content_length", return_value=200 * MB), \
             patch.object(ht, "_ask_threshold_bytes", return_value=50 * MB), \
             patch.object(ht, "_build_safe_opener") as opener:
            res = ht.fetch_geoboundaries_network_phase("ZZZ", "ADM9")
        self.assertEqual(res["status"], "PREVIEW_REQUIRED")
        self.assertEqual(res["arguments"], {"iso3": "ZZZ", "admin_level": "ADM9", "confirmed": True})
        opener.assert_not_called()          # nothing was downloaded


class TestGeoboundariesFailureNamesTheStage(unittest.TestCase):
    """The unexplained 2026-10-13 tester failure: one message covered both requests. The lookup and the file download are told apart now."""

    def setUp(self):
        from cartogen_ai.core.agent.tools import humanitarian_tools as ht
        self.ht = ht
        if hasattr(ht._LOOKUP_CACHE, "clear"):
            ht._LOOKUP_CACHE.clear()

    class _Resp:
        def __init__(self, body): self.body = body
        def read(self, amt=-1): return self.body
        def __enter__(self): return self
        def __exit__(self, *a): return False

    def test_a_failed_lookup_keeps_the_api_request_wording(self):
        ht = self.ht
        with patch.object(ht, "_qgis_urlopen", side_effect=OSError("network unreachable")):
            res = ht.fetch_geoboundaries_network_phase("QQQ", "ADM1")
        self.assertIn("geoBoundaries lookup failed", res["error"])
        self.assertIn("geoboundaries.org", res["error"])        # names the site, in a sentence a person can act on

    def test_a_failed_file_download_names_the_stage_the_host_and_the_exception(self):
        ht = self.ht
        api = b'{"gjDownloadURL": "https://raw.githubusercontent.com/x/y/z.geojson", "boundaryName": "Q"}'
        failing = MagicMock()
        failing.open.side_effect = OSError("proxy refused")
        with patch.object(ht, "_qgis_urlopen", return_value=self._Resp(api)), \
             patch.object(ht, "_is_safe_url", return_value=None), \
             patch.object(ht, "_content_length", return_value=1000), \
             patch.object(ht, "_build_safe_opener", return_value=failing):
            res = ht.fetch_geoboundaries_network_phase("QQQ", "ADM2")
        msg = res["error"]
        self.assertIn("Do NOT substitute", msg)       # Jordan ADM1 hand test: the model drew 12 capitals from memory after both downloads failed
        self.assertIn("boundary file could not be downloaded", msg)
        self.assertIn("raw.githubusercontent.com", msg)
        self.assertIn("OSError", msg)
        self.assertIn("lookup", msg)                      # says the lookup itself worked
        self.assertNotIn("API request failed", msg)
        self.assertNotIn("?", msg.split("Do NOT")[0])         # no link with a query string in the message


if __name__ == "__main__":
    unittest.main()


class TestContentLengthProbe(unittest.TestCase):
    """rc21 PC run, row C28 (2026-12-18): no large-download card on the first or the repeat request. A HEAD that gives no size ended the probe; a ranged GET is the fallback."""

    @staticmethod
    def _opener(replies):
        """An opener whose open() answers per method with a headers dict, or raises when the entry is an exception."""
        calls = []

        def open_(req, timeout=None):
            calls.append((req.get_method(), req.headers.get("Range")))
            reply = replies[req.get_method()]
            if isinstance(reply, Exception):
                raise reply
            resp = MagicMock()
            resp.headers = reply
            resp.__enter__ = lambda s: s
            resp.__exit__ = lambda s, *a: False
            return resp
        opener = MagicMock()
        opener.open = open_
        return opener, calls

    def test_head_with_a_length_is_enough(self):
        opener, calls = self._opener({"HEAD": {"Content-Length": "5119846"}})
        with patch.object(ht, "_build_safe_opener", return_value=opener):
            self.assertEqual(ht._content_length("https://x.invalid/a"), 5119846)
        self.assertEqual([c[0] for c in calls], ["HEAD"])

    def test_a_head_without_a_length_falls_back_to_a_ranged_get(self):
        opener, calls = self._opener({"HEAD": {}, "GET": {"Content-Range": "bytes 0-0/5119846", "Content-Length": "1"}})
        with patch.object(ht, "_build_safe_opener", return_value=opener):
            self.assertEqual(ht._content_length("https://x.invalid/a"), 5119846)      # the total, not the 1 byte that was sent
        self.assertEqual(calls, [("HEAD", None), ("GET", "bytes=0-0")])

    def test_a_refused_head_falls_back_and_a_server_that_ignores_range_gives_its_content_length(self):
        opener, _ = self._opener({"HEAD": OSError("405"), "GET": {"Content-Length": "5119846"}})
        with patch.object(ht, "_build_safe_opener", return_value=opener):
            self.assertEqual(ht._content_length("https://x.invalid/a"), 5119846)

    def test_no_size_anywhere_is_unknown_not_an_error(self):
        opener, _ = self._opener({"HEAD": OSError("x"), "GET": {}})
        with patch.object(ht, "_build_safe_opener", return_value=opener):
            self.assertIsNone(ht._content_length("https://x.invalid/a"))

    def test_the_size_helper_reads_the_total_of_a_content_range_and_ignores_junk(self):
        self.assertEqual(ht._size_from_headers({"Content-Range": "bytes 0-0/77"}), 77)
        self.assertIsNone(ht._size_from_headers({"Content-Range": "bytes 0-0/*"}))
        self.assertIsNone(ht._size_from_headers({"Content-Length": "abc"}))
        self.assertIsNone(ht._size_from_headers(None))
