import base64
import hashlib
import json
import time
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlsplit

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa

from cartogen_ai.core.agent.cartogen_identity import (
    CLIENT_ID, ISSUER_PATH, PRODUCT, SKU, CartogenIdentityClient,
)


def b64url(value):
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


class FakeResponse:
    def __init__(self, status, body):
        self.status_code = status
        self._body = body

    def json(self):
        return self._body


class TestCartogenIdentityClient(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        cls.public = cls.private.public_key().public_numbers()
        cls.kid = "test-key-2026"

    def _signed_id_token(self, nonce):
        issuer = "https://portal.test" + ISSUER_PATH
        header = b64url(json.dumps({"alg": "RS256", "kid": self.kid, "typ": "JWT"}).encode())
        claims = b64url(json.dumps({"iss": issuer, "aud": CLIENT_ID, "sub": "opaque-subject",
                                   "nonce": nonce, "iat": int(time.time()), "exp": int(time.time()) + 300}).encode())
        signed = f"{header}.{claims}".encode("ascii")
        signature = self.private.sign(signed, padding.PKCS1v15(), hashes.SHA256())
        return f"{header}.{claims}.{b64url(signature)}"

    def _client(self, handler=None):
        session = Mock()
        issuer = "https://portal.test" + ISSUER_PATH
        discovery = {"issuer": issuer, "authorization_endpoint": "https://portal.test/wp-admin/admin-post.php?action=cartogen_authorize",
                     "token_endpoint": issuer + "/token", "jwks_uri": issuer + "/.well-known/jwks.json",
                     "revocation_endpoint": issuer + "/revoke", "code_challenge_methods_supported": ["S256"]}
        jwks = {"keys": [{"kid": self.kid, "kty": "RSA", "use": "sig", "alg": "RS256",
                           "n": b64url(self.public.n.to_bytes((self.public.n.bit_length() + 7) // 8, "big")),
                           "e": b64url(self.public.e.to_bytes((self.public.e.bit_length() + 7) // 8, "big"))}]}

        def request(method, url, **kwargs):
            if url.endswith("openid-configuration"):
                return FakeResponse(200, discovery)
            if url.endswith("jwks.json"):
                return FakeResponse(200, jwks)
            if handler:
                return handler(method, url, kwargs)
            return FakeResponse(404, {"error": "not_found"})

        session.request.side_effect = request
        return CartogenIdentityClient("https://portal.test", session=session), session

    def test_discovery_and_pkce_authorization_request_match_issuer_contract(self):
        client, _ = self._client()
        verifier = "v" * 43
        url = client.authorization_url("http://127.0.0.1:39123/cartogen/callback", "s" * 43, "n" * 43, verifier)
        query = parse_qs(urlsplit(url).query)
        self.assertEqual(urlsplit(url).path, "/wp-admin/admin-post.php")
        self.assertEqual(query["client_id"], [CLIENT_ID])
        self.assertEqual(query["scope"], ["openid profile cartogen.ai"])
        self.assertEqual(query["code_challenge_method"], ["S256"])
        self.assertEqual(query["code_challenge"], [b64url(hashlib.sha256(verifier.encode()).digest())])

    def test_discovery_must_match_configured_issuer_and_callback_must_be_loopback(self):
        client, _ = self._client()
        with self.assertRaisesRegex(ValueError, "ephemeral localhost"):
            client.authorization_url("https://attacker.test/callback", "s" * 43, "n" * 43, "v" * 43)
        session = Mock()
        session.request.return_value = FakeResponse(200, {"issuer": "https://attacker.test"})
        with self.assertRaisesRegex(RuntimeError, "different issuer"):
            CartogenIdentityClient("https://portal.test", session=session).discovery()

    def test_code_exchange_verifies_signature_issuer_audience_and_nonce(self):
        nonce = "n" * 43

        def handler(method, url, kwargs):
            self.assertEqual(method, "POST")
            self.assertIn("grant_type=authorization_code", kwargs["data"].decode())
            return FakeResponse(200, {"access_token": "access", "token_type": "Bearer", "refresh_token": "refresh",
                                      "id_token": self._signed_id_token(nonce), "expires_in": 600})

        client, _ = self._client(handler)
        result = client.exchange_code("one-time-code", "http://127.0.0.1:39123/cartogen/callback", "v" * 43, nonce)
        self.assertEqual(result["access_token"], "access")
        self.assertEqual(result["refresh_token"], "refresh")
        self.assertEqual(result["subject"], "opaque-subject")

    def test_callback_state_is_checked_before_network_exchange(self):
        client, session = self._client()
        with self.assertRaisesRegex(RuntimeError, "state did not match"):
            client.complete_callback({"state": "wrong", "code": "code"}, {"state": "expected"})
        with self.assertRaisesRegex(RuntimeError, "state did not match"):
            client.complete_callback({"state": ["expected", "attacker"], "code": ["code"]}, {"state": "expected"})
        session.request.assert_not_called()

    def test_refresh_rotation_and_revoke_use_public_client_form_contract(self):
        calls = []

        def handler(method, url, kwargs):
            calls.append((method, url, kwargs))
            if url.endswith("/token"):
                return FakeResponse(200, {"access_token": "new-access", "token_type": "Bearer",
                                          "refresh_token": "new-refresh", "expires_in": 600})
            return FakeResponse(200, {})

        client, _ = self._client(handler)
        result = client.refresh("old-refresh")
        client.revoke(result["refresh_token"])
        self.assertEqual(result["refresh_token"], "new-refresh")
        self.assertIn("grant_type=refresh_token", calls[0][2]["data"].decode())
        self.assertIn("token=new-refresh", calls[1][2]["data"].decode())

    def test_entitlements_filter_exact_paid_product_and_current_period(self):
        now = datetime.now(timezone.utc)
        start = (now - timedelta(days=1)).strftime("%Y-%m-%d %H:%M:%S")
        end = (now + timedelta(days=2)).strftime("%Y-%m-%d %H:%M:%S")
        exact = {"product": PRODUCT, "sku": SKU, "billing_period": "monthly", "included_credits": 0,
                 "seats": 1, "period_start": start, "period_end": end}

        def handler(method, url, kwargs):
            self.assertEqual(kwargs["headers"]["Authorization"], "Bearer access-token")
            return FakeResponse(200, {"entitlements": [exact, {**exact, "sku": "HS-CARTOGEN-SEAT"},
                                                          {**exact, "seats": True}]})

        client, _ = self._client(handler)
        self.assertEqual(client.entitlements("access-token"), [exact])

    def test_entitlement_errors_fail_closed(self):
        def handler(_method, _url, _kwargs):
            return FakeResponse(503, {"error": "authority_unavailable"})

        client, _ = self._client(handler)
        with self.assertRaisesRegex(RuntimeError, "503: authority_unavailable"):
            client.entitlements("access-token")

    def test_identity_redirect_is_refused_and_token_verifier_is_not_forwarded(self):
        session = Mock()
        session.request.return_value = FakeResponse(307, {})
        client = CartogenIdentityClient("https://portal.test", session=session)
        with self.assertRaisesRegex(RuntimeError, "unexpected redirect"):
            client._request("POST", client.issuer + "/token", data=b"code_verifier=secret")
        self.assertFalse(session.request.call_args.kwargs["allow_redirects"])

    def test_qgis_transport_disables_redirects_for_oauth_secrets(self):
        client = CartogenIdentityClient("https://portal.test")
        client._use_qgis = True
        from cartogen_ai.core.agent import cartogen_identity
        with patch.object(cartogen_identity.net, "request", return_value=(200, [], b"{}")) as request:
            client._request("POST", client.issuer + "/token", data=b"code_verifier=secret")
        self.assertFalse(request.call_args.kwargs["follow_redirects"])

    def test_qgis_transport_uses_single_redirect_free_hop_when_requested(self):
        from cartogen_ai.core import net
        hop = Mock(return_value=net.Reply(ok=False, status=307, headers=[], body=b"", error="redirect", timed_out=False))
        with patch.object(net, "_qgis_hop", hop), patch.object(net, "_qgis_send_following") as following:
            result = net._qgis_send("POST", "https://portal.test/token", [], b"secret", 15,
                                    follow_redirects=False)
        self.assertEqual(result.status, 307)
        hop.assert_called_once()
        following.assert_not_called()


if __name__ == "__main__":
    unittest.main()
