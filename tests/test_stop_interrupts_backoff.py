"""Pressing Stop must cut a rate-limit / retry backoff short instead of sleeping it out."""
import time
import unittest
from unittest import mock

from cartogen_ai.infrastructure.providers import base


class _Resp:
    def __init__(self, code):
        self.status_code = code
        self.headers = {}
        self.text = ""


class TestStopInterruptsBackoff(unittest.TestCase):
    def test_wait_returns_early_when_stopped(self):
        with mock.patch.object(base, "_user_stopped", return_value=True):
            t = time.monotonic()
            self.assertTrue(base.wait_unless_stopped(30))
            self.assertLess(time.monotonic() - t, 1)

    def test_wait_completes_when_not_stopped(self):
        with mock.patch.object(base, "_user_stopped", return_value=False):
            self.assertFalse(base.wait_unless_stopped(0.05))

    def test_stop_pressed_mid_wait_ends_it(self):
        flips = iter([False, False, True, True, True])
        with mock.patch.object(base, "_user_stopped", side_effect=lambda: next(flips)), \
                mock.patch.object(base, "_stop_watch_registered", return_value=True), \
                mock.patch.object(base.time, "sleep") as slept:
            self.assertTrue(base.wait_unless_stopped(30))
            self.assertLess(slept.call_count, 5)               # not 120 quarter-second naps

    def test_429_retry_loop_gives_up_at_once_after_stop(self):
        calls = []

        def send():
            calls.append(1)
            return _Resp(429)
        with mock.patch.object(base, "_user_stopped", return_value=True), \
                mock.patch.object(base, "_quota_will_not_clear", return_value=False):
            t = time.monotonic()
            resp = base._request_with_retry(send, 5, 2)
        self.assertEqual(resp.status_code, 429)
        self.assertEqual(len(calls), 1)
        self.assertLess(time.monotonic() - t, 1)


if __name__ == "__main__":
    unittest.main()
