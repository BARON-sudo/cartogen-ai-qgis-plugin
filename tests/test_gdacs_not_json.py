"""GDACS answering with something that is not JSON must say so, not blame the internet connection or the proxy."""
import contextlib
import io
import json
import unittest
from unittest import mock

from cartogen_ai.core.agent.tools import hazard_monitoring_tools as hm


class _Resp(io.BytesIO):
    pass


def _opener(bodies):
    it = iter(bodies)

    @contextlib.contextmanager
    def fake(req, timeout=30):
        yield _Resp(next(it))
    return fake


class TestGdacsNotJson(unittest.TestCase):
    def test_html_both_times_gives_an_honest_message(self):
        with mock.patch.object(hm, "urlopen_with_retry", _opener([b"<html>busy</html>", b"<html>busy</html>"])):
            data, error = hm._gdacs_event_list()
        self.assertIsNone(data)
        self.assertIn("not with event data", error)
        self.assertIn("<html>busy", error)
        self.assertNotIn("proxy", error.lower())

    def test_second_url_form_is_tried_after_a_non_json_answer(self):
        good = json.dumps({"features": []}).encode()
        with mock.patch.object(hm, "urlopen_with_retry", _opener([b"", good])):
            data, error = hm._gdacs_event_list()
        self.assertEqual((data, error), ({"features": []}, None))


if __name__ == "__main__":
    unittest.main()
