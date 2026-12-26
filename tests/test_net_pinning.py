"""The connection of a model-named URL goes to the address that was vetted, so DNS rebinding cannot reach an internal host.

External audit of 1.20.0 (2026-12-18, P1 network boundary): _is_safe_url resolved the host and checked the answer, then the transport
resolved the name again. These tests run a real local server and make the resolver lie the second time."""
import socket
import threading
import unittest
import urllib.error
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest.mock import patch

from cartogen_ai.core import net
from cartogen_ai.core.agent.tools import vector_tools as vt

PUBLIC = "93.184.216.34"      # example.com's documented address; nothing connects to it here


class _Server:
    def __init__(self, test):
        self.hits = []
        hits = self.hits

        class H(BaseHTTPRequestHandler):
            def do_GET(self):
                hits.append((self.path, self.headers.get("Host")))
                body = b"internal-secret"
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass

        self.srv = HTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        test.addCleanup(self.srv.server_close)
        test.addCleanup(self.srv.shutdown)
        self.port = self.srv.server_address[1]


def _resolver(*answers):
    """socket.getaddrinfo replacement: the first call returns answers[0], the second answers[1], and so on (the last one repeats)."""
    calls = []

    def fake(host, port, *args, **kwargs):
        ip = answers[min(len(calls), len(answers) - 1)]
        calls.append(ip)
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, port or 0))]
    fake.calls = calls
    return fake


class TestAddressRule(unittest.TestCase):
    def test_non_public_ranges_are_refused_including_wrapped_and_carrier_nat(self):
        for address in ("127.0.0.1", "10.1.2.3", "192.168.0.9", "172.16.5.5", "169.254.169.254", "0.0.0.0",  # noqa: S104 -- an address to refuse, not a bind "224.0.0.1",
                        "100.64.0.1", "::1", "fe80::1", "fc00::1", "::ffff:127.0.0.1", "::ffff:169.254.169.254"):
            self.assertIsNotNone(net.blocked_address_reason(address), address)

    def test_public_addresses_pass(self):
        for address in (PUBLIC, "8.8.8.8", "2606:4700:4700::1111"):
            self.assertIsNone(net.blocked_address_reason(address), address)


class TestRebinding(unittest.TestCase):
    def test_a_name_that_turns_internal_after_the_check_is_refused_and_never_connected(self):
        server = _Server(self)
        url = f"http://rebind.example:{server.port}/data.geojson"
        fake = _resolver(PUBLIC, "127.0.0.1")
        with patch("socket.getaddrinfo", fake), patch.object(net, "proxy_in_use", return_value=False):
            self.assertIsNone(vt._is_safe_url(url), "the early check sees the public answer")
            with self.assertRaises(urllib.error.URLError) as cm:
                net.stream_following(url, timeout=5, check_url=vt._is_safe_url, pin_addresses=True)
        self.assertIn("non-public address (127.0.0.1)", str(cm.exception))
        self.assertEqual(server.hits, [], "the internal server must never receive a request")

    def test_one_internal_answer_among_public_ones_refuses_the_name(self):
        def fake(host, port, *args, **kwargs):
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (PUBLIC, port)), (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.5", port))]
        with patch("socket.getaddrinfo", fake), patch.object(net, "proxy_in_use", return_value=False), \
                self.assertRaises(urllib.error.URLError):
            net.stream_following("http://mixed.example/x", timeout=5, pin_addresses=True)

    def test_the_safe_opener_pins_the_connection(self):
        with patch.object(net, "stream_following", return_value="r") as follow:
            self.assertEqual(vt._build_safe_opener().open(net.build_request("https://example.org/x"), timeout=7), "r")
        self.assertTrue(follow.call_args.kwargs["pin_addresses"])
        self.assertIs(follow.call_args.kwargs["check_url"], vt._is_safe_url)

    def test_a_redirect_to_an_internal_name_is_stopped_at_the_connection_even_if_the_early_check_is_fooled(self):
        server = _Server(self)

        class Redirector(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(302)
                self.send_header("Location", f"http://sneaky.example:{server.port}/internal")
                self.send_header("Content-Length", "0")
                self.end_headers()

            def log_message(self, *a):
                pass

        front = HTTPServer(("127.0.0.1", 0), Redirector)
        threading.Thread(target=front.serve_forever, daemon=True).start()
        self.addCleanup(front.server_close)
        self.addCleanup(front.shutdown)
        real = socket.getaddrinfo

        def fake(host, port, *args, **kwargs):
            if host in ("front.example", "sneaky.example"):
                return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", port))]
            return real(host, port, *args, **kwargs)
        original = net.blocked_address_reason
        calls = {"n": 0}

        def selective(address):
            # let the FIRST connection (to the front door) through, refuse every later one to a loopback address
            calls["n"] += 1
            return None if calls["n"] == 1 else original(address)
        with patch("socket.getaddrinfo", fake), patch.object(net, "proxy_in_use", return_value=False), \
                patch.object(net, "blocked_address_reason", selective), self.assertRaises(urllib.error.URLError):
            net.stream_following(f"http://front.example:{front.server_address[1]}/start", timeout=5,
                                 check_url=lambda u: None, pin_addresses=True)
        self.assertEqual(server.hits, [])


class TestPinnedFetchWorks(unittest.TestCase):
    def test_a_vetted_address_is_connected_to_and_the_host_header_keeps_the_name(self):
        server = _Server(self)
        fake = _resolver("127.0.0.1")
        with patch("socket.getaddrinfo", fake), patch.object(net, "proxy_in_use", return_value=False), \
                patch.object(net, "blocked_address_reason", return_value=None), \
                net.stream_following(f"http://data.example:{server.port}/ok", timeout=5, pin_addresses=True) as r:
            self.assertEqual(r.read(), b"internal-secret")
        self.assertEqual(server.hits, [("/ok", f"data.example:{server.port}")])
        self.assertEqual(len(fake.calls), 1, "the name is looked up once, by the connection")

    def test_a_proxy_keeps_the_previous_path_because_the_proxy_resolves_names(self):
        # PLAN-121 (R30): only when the proxy's policy has been approved; without it the call is refused (tests/test_phase5_safe_defaults.py).
        with patch.object(net, "proxy_in_use", return_value=True), patch.object(net, "proxy_policy_approved", return_value=True), \
                patch.object(net, "_stream_open_once") as old_path, patch.object(net, "_pinned_open_once") as pinned:
            old_path.return_value.status = 200
            net.stream_following("https://example.org/x", timeout=5, pin_addresses=True)
        old_path.assert_called_once()
        pinned.assert_not_called()


if __name__ == "__main__":
    unittest.main()
