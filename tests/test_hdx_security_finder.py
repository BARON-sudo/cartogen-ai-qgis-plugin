"""find_hdx_security_datasets, pure part: the search URL, the ranking and the handling rules, on records in HDX's real shape (read 2026-12-05). No network."""
import unittest
from datetime import date

from cartogen_ai.core.agent.tools import hdx_security_finder as sf


def pkg(name, modified, org="awsd", archived=False, licence="cc-by-igo", fmts=("CSV", "XLSX")):
    return {"name": name, "title": name.replace("-", " ").title(), "last_modified": modified, "organization": {"title": org}, "license_id": licence, "license_title": "Creative Commons Attribution for IGOs",
            "archived": archived, "resources": [{"format": f, "url": f"https://data.humdata.org/x.{f.lower()}"} for f in fmts]}


class TestSearchUrl(unittest.TestCase):
    def test_a_topic_url_carries_the_words_the_publisher_filter_and_the_country(self):
        url = sf.build_search_url("aid_worker_incidents", "SDN")
        self.assertIn("q=aid%20worker%20security", url)
        self.assertIn("groups%3Asdn", url)
        self.assertIn("organization%3A%28awsd%29", url)
        self.assertIn("sort=metadata_modified%20desc", url)

    def test_a_topic_with_no_publisher_filter_and_no_country_has_neither(self):
        url = sf.build_search_url("explosive_ordnance")
        self.assertNotIn("fq=", url)
        self.assertIn("explosive%20ordnance", url)


class TestSummary(unittest.TestCase):
    def test_datasets_are_newest_first_archived_last_and_old_ones_are_flagged_stale(self):
        today = date(2026, 12, 5)
        out = sf.summarise_security("aid_worker_incidents", [pkg("old-set", "2023-01-10T00:00:00"), pkg("new-set", "2026-12-04T00:00:00"), pkg("gone", "2026-12-01T00:00:00", archived=True)], 3, today)
        self.assertEqual([d["name"] for d in out["datasets"]], ["new-set", "old-set", "gone"])
        by = {d["name"]: d for d in out["datasets"]}
        self.assertFalse(by["new-set"]["stale"])
        self.assertTrue(by["old-set"]["stale"])
        self.assertEqual(by["new-set"]["load_with"], "load_hdx_resource(dataset='new-set')")
        self.assertEqual(by["new-set"]["formats"], ["CSV", "XLSX"])

    def test_every_reply_carries_the_handling_rules_and_the_topic_handling(self):
        out = sf.summarise_security("attacks_on_health_care", [pkg("a", "2026-11-30T00:00:00")], 1, date(2026, 12, 5))
        self.assertEqual(len(out["rules"]), 5)
        self.assertIn("Never say or imply who was responsible", " ".join(out["rules"]))
        self.assertIn("a floor, not a full count", out["handling"])

    def test_nothing_found_says_so_and_forbids_substitution(self):
        out = sf.summarise_security("explosive_ordnance", [], 0)
        self.assertTrue(out["no_data"])
        self.assertIn("do not substitute", out["message"])
        self.assertIn("do not estimate contamination", out["message"])

    def test_when_everything_found_is_old_the_reply_says_to_state_how_old(self):
        out = sf.summarise_security("security_incidents", [pkg("ukraine-security-incidents", "2023-03-01T00:00:00", org="ocha-ukraine")], 1, date(2026, 12, 5))
        self.assertIn("more than 24 months", out["staleness_warning"])

    def test_duplicates_and_records_without_a_name_are_dropped(self):
        out = sf.summarise_security("road_access", [pkg("a", "2026-01-01T00:00:00"), pkg("a", "2026-02-01T00:00:00"), {"title": "no name"}, None], None, date(2026, 12, 5))
        self.assertEqual([d["name"] for d in out["datasets"]], ["a"])


class TestTool(unittest.TestCase):
    def test_conflict_events_are_redirected_not_searched(self):
        out = sf.find_hdx_security_datasets("conflict_events")
        self.assertIn("fetch_hapi_data", out["redirect"])
        self.assertEqual(len(out["rules"]), 5)

    def test_bad_input_is_a_plain_error(self):
        self.assertIn("topic must be one of", sf.find_hdx_security_datasets("weather")["error"])
        self.assertIn("3-letter", sf.find_hdx_security_datasets("road_access", "Sudan")["error"])

    def test_every_topic_names_its_provider_and_its_handling(self):
        for topic, spec in sf.TOPICS.items():
            self.assertTrue(spec["provider"] and spec["handling"] and spec["query"], topic)


if __name__ == "__main__":
    unittest.main()


class TestTopicRelevance(unittest.TestCase):
    def test_an_unrelated_dataset_that_matched_the_words_is_set_aside_for_publisher_free_topics(self):
        pk = [{"name": "roads-sd", "title": "Sudan roads", "notes": "Road network lines.", "last_modified": "2026-11-01"},
              {"name": "incidents-sd", "title": "Sudan security incidents 2026", "notes": "", "last_modified": "2026-11-01"}]
        out = sf.summarise_security("security_incidents", pk, today=date(2026, 12, 6))
        self.assertEqual([d["name"] for d in out["datasets"]], ["incidents-sd"])
        self.assertIn("1 search result", out["set_aside"])

    def test_with_nothing_relevant_the_reply_says_no_data(self):
        out = sf.summarise_security("explosive_ordnance", [{"name": "roads", "title": "Roads", "notes": ""}])
        self.assertTrue(out.get("no_data"))


class TestNoCountryIsNotAReasonToAsk(unittest.TestCase):
    """rc21 PC run, row C34 step 3 (2026-12-18): 'Is there open data on landmine contamination?' was answered with a question about which area."""

    def test_the_description_says_the_country_is_optional_and_not_to_ask_for_one(self):
        from cartogen_ai.core.agent.prompts import TOOLS_SCHEMA
        spec = next(t for t in TOOLS_SCHEMA if t["function"]["name"] == "find_hdx_security_datasets")["function"]
        self.assertIn("never ask which area first", spec["description"])
        self.assertNotIn("iso3", spec["parameters"]["required"])

    def test_a_search_with_no_country_says_it_is_global_and_to_answer_first(self):
        from unittest.mock import patch
        body = b'{"success": true, "result": {"count": 0, "results": []}}'
        resp = type("R", (), {"__enter__": lambda s: s, "__exit__": lambda s, *a: False})()
        with patch.object(sf.ht, "_qgis_urlopen", return_value=resp), patch.object(sf.ht, "_read_capped", return_value=body):
            out = sf.find_hdx_security_datasets("explosive_ordnance")
        self.assertTrue(out["no_data"])
        self.assertIn("Do not ask for an area", out["country_note"])
