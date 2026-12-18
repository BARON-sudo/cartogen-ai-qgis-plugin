"""Client for the scoped WordPress Cartogen OAuth and entitlement contract.

This module speaks only to the identity issuer. The gateway consumes the short
lived access token returned here as its Bearer credential and remains the
authority for every model operation.
"""

import base64
import hashlib
import hmac
import json
import secrets
import time
from urllib.parse import parse_qs, urlencode, urlsplit

import requests  # type: ignore[import-untyped]

from .. import net


CLIENT_ID = "cartogen-qgis"
SCOPE = "openid profile cartogen.ai"
PRODUCT = "cartogen.qgis.ai"
SKU = "CARTOGEN-QGIS-AI-MONTHLY"
ISSUER_PATH = "/wp-json/cartogen-identity/v1"


def _b64url(value):
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


def _unb64url(value):
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def _query_value(query, name):
    value = query.get(name)
    if isinstance(value, (list, tuple)):
        return value[0] if len(value) == 1 and isinstance(value[0], str) else ""
    return value if isinstance(value, str) else ""


def issuer_for(base_url):
    parsed = urlsplit(str(base_url or "").strip())
    if parsed.scheme not in {"https", "http"} or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("Cartogen issuer URL must be an absolute HTTP(S) URL")
    if parsed.scheme == "http" and parsed.hostname not in {"localhost", "127.0.0.1", "::1"}:
        raise ValueError("Cartogen issuer URL must use HTTPS")
    if parsed.query or parsed.fragment:
        raise ValueError("Cartogen issuer URL cannot contain a query or fragment")
    origin = f"{parsed.scheme}://{parsed.netloc}"
    path = parsed.path.rstrip("/")
    if path.endswith(ISSUER_PATH):
        return origin + path
    if path.endswith("/api"):
        path = path[:-4]
    return origin + path + ISSUER_PATH


def _verify_id_token(token, jwks, issuer, nonce):
    """Verify the issuer's RS256 ID token and bind it to this login attempt."""
    try:
        header_part, claims_part, signature_part = token.split(".")
        header = json.loads(_unb64url(header_part))
        claims = json.loads(_unb64url(claims_part))
        keys = jwks.get("keys") if isinstance(jwks, dict) else None
        key = next((item for item in keys or [] if item.get("kid") == header.get("kid")), None)
        if (header.get("alg") != "RS256" or header.get("typ") != "JWT"
                or not isinstance(key, dict) or key.get("kty") != "RSA"
                or key.get("use") != "sig" or key.get("alg") != "RS256"):
            raise ValueError
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import padding, rsa
        public_key = rsa.RSAPublicNumbers(
            int.from_bytes(_unb64url(key["e"]), "big"),
            int.from_bytes(_unb64url(key["n"]), "big"),
        ).public_key()
        public_key.verify(
            _unb64url(signature_part),
            f"{header_part}.{claims_part}".encode("ascii"),
            padding.PKCS1v15(), hashes.SHA256(),
        )
    except ImportError as error:
        raise RuntimeError("Secure Cartogen sign-in needs the cryptography package") from error
    except Exception as error:
        raise RuntimeError("Cartogen sign-in returned an invalid ID token") from error
    now = int(time.time())
    issued_at = claims.get("iat")
    if (claims.get("iss") != issuer or claims.get("aud") != CLIENT_ID
            or claims.get("nonce") != nonce or not isinstance(claims.get("sub"), str)
            or not isinstance(claims.get("exp"), int) or claims["exp"] <= now
            or not isinstance(issued_at, int) or issued_at > now + 30
            or claims["exp"] <= issued_at or claims["exp"] - issued_at > 630
            or ("nbf" in claims and (not isinstance(claims["nbf"], int) or claims["nbf"] > now))):
        raise RuntimeError("Cartogen sign-in returned an ID token for a different or expired session")
    return claims


class CartogenIdentityClient:
    """OAuth code/PKCE, refresh, revocation and paid-entitlement client."""

    def __init__(self, base_url, session=None, timeout=15):
        self.issuer = issuer_for(base_url)
        self._use_qgis = session is None and net.QGIS_NETWORK_AVAILABLE
        self.session = None if self._use_qgis else (session or requests.Session())
        self.timeout = timeout
        self._discovery = None

    def _request(self, method, url, *, headers=None, data=None):
        headers = {"Accept": "application/json", **(headers or {})}
        if self._use_qgis:
            status, _reply_headers, raw = net.request(method, url, headers, data, self.timeout, follow_redirects=False)
            try:
                body = json.loads(raw.decode("utf-8")) if raw else {}
            except (ValueError, UnicodeDecodeError):
                body = {}
        else:
            response = self.session.request(method, url, headers=headers, data=data,
                                            timeout=self.timeout, allow_redirects=False)
            status = response.status_code
            try:
                body = response.json()
            except ValueError:
                body = {}
        if 300 <= status < 400:
            raise RuntimeError("Cartogen identity endpoint attempted an unexpected redirect")
        if status >= 400:
            code = body.get("error") if isinstance(body, dict) else None
            raise RuntimeError(f"Cartogen identity request failed ({status}{': ' + code if code else ''})")
        if not isinstance(body, dict):
            raise RuntimeError("Cartogen identity service returned an invalid response")
        return body

    def discovery(self):
        if self._discovery is None:
            result = self._request("GET", self.issuer + "/.well-known/openid-configuration")
            if result.get("issuer") != self.issuer:
                raise RuntimeError("Cartogen identity discovery returned a different issuer")
            needed = ("authorization_endpoint", "token_endpoint", "jwks_uri", "revocation_endpoint")
            if any(not isinstance(result.get(key), str) or not result[key].startswith("https://") for key in needed):
                raise RuntimeError("Cartogen identity discovery is missing secure OAuth endpoints")
            if (result.get("token_endpoint") != self.issuer + "/token"
                    or result.get("jwks_uri") != self.issuer + "/.well-known/jwks.json"
                    or result.get("revocation_endpoint") != self.issuer + "/revoke"):
                raise RuntimeError("Cartogen identity discovery returned an unexpected token or key endpoint")
            issuer_parts = urlsplit(self.issuer)
            auth_parts = urlsplit(result["authorization_endpoint"])
            if (auth_parts.scheme != "https" or auth_parts.netloc != issuer_parts.netloc
                    or auth_parts.path != issuer_parts.path.rsplit("/wp-json/", 1)[0] + "/wp-admin/admin-post.php"
                    or parse_qs(auth_parts.query).get("action") != ["cartogen_authorize"]):
                raise RuntimeError("Cartogen identity discovery returned an unexpected browser authorization endpoint")
            if "S256" not in result.get("code_challenge_methods_supported", []):
                raise RuntimeError("Cartogen identity issuer does not support PKCE S256")
            self._discovery = result
        return dict(self._discovery)

    def authorization_url(self, redirect_uri, state, nonce, verifier):
        parsed = urlsplit(redirect_uri)
        if (parsed.scheme != "http" or parsed.hostname not in {"127.0.0.1", "::1"}
                or not parsed.port or parsed.path != "/cartogen/callback"
                or parsed.query or parsed.fragment or parsed.username or parsed.password):
            raise ValueError("OAuth callback must be an ephemeral localhost /cartogen/callback URL")
        if not all(isinstance(value, str) and value for value in (state, nonce, verifier)):
            raise ValueError("OAuth state, nonce and PKCE verifier are required")
        discovery = self.discovery()
        if (len(state) < 32 or len(state) > 128 or len(nonce) < 32 or len(nonce) > 128
                or len(verifier) != 43 or any(c not in "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_" for c in state + nonce + verifier)):
            raise ValueError("OAuth state and nonce must be 32-128 URL-safe characters and the PKCE verifier must be 43")
        challenge = _b64url(hashlib.sha256(verifier.encode("ascii")).digest())
        params = {
            "client_id": CLIENT_ID, "response_type": "code", "scope": SCOPE,
            "redirect_uri": redirect_uri, "state": state, "nonce": nonce,
            "code_challenge": challenge, "code_challenge_method": "S256",
        }
        separator = "&" if "?" in discovery["authorization_endpoint"] else "?"
        return discovery["authorization_endpoint"] + separator + urlencode(params)

    def create_login_request(self, redirect_uri):
        """Create a fresh PKCE login request and its private callback state."""
        transaction = {
            "state": secrets.token_urlsafe(32),
            "nonce": secrets.token_urlsafe(32),
            "verifier": secrets.token_urlsafe(32),
            "redirect_uri": redirect_uri,
        }
        url = self.authorization_url(redirect_uri, transaction["state"], transaction["nonce"], transaction["verifier"])
        return url, transaction

    def complete_callback(self, query, transaction):
        """Validate the loopback response before exchanging its one-time code."""
        state = transaction.get("state") if isinstance(transaction, dict) else None
        if not isinstance(query, dict) or not isinstance(state, str) or not hmac.compare_digest(_query_value(query, "state"), state):
            raise RuntimeError("Cartogen sign-in callback state did not match")
        if _query_value(query, "error"):
            raise RuntimeError("Cartogen sign-in was cancelled or refused")
        code = _query_value(query, "code")
        if not code:
            raise RuntimeError("Cartogen sign-in callback did not contain an authorization code")
        return self.exchange_code(code, transaction["redirect_uri"], transaction["verifier"], transaction["nonce"])

    def exchange_code(self, code, redirect_uri, verifier, nonce):
        discovery = self.discovery()
        result = self._request("POST", discovery["token_endpoint"],
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            data=urlencode({"grant_type": "authorization_code", "client_id": CLIENT_ID,
                "code": code, "redirect_uri": redirect_uri, "code_verifier": verifier}).encode("ascii"))
        if (not all(isinstance(result.get(key), str) and result[key] for key in ("access_token", "refresh_token", "id_token"))
                or result.get("token_type") != "Bearer" or type(result.get("expires_in")) is not int
                or not 1 <= result["expires_in"] <= 600):
            raise RuntimeError("Cartogen identity token response is incomplete")
        jwks = self._request("GET", discovery["jwks_uri"])
        claims = _verify_id_token(result["id_token"], jwks, self.issuer, nonce)
        return {"access_token": result["access_token"], "refresh_token": result["refresh_token"],
                "expires_in": result.get("expires_in"), "subject": claims["sub"]}

    def refresh(self, refresh_token):
        discovery = self.discovery()
        result = self._request("POST", discovery["token_endpoint"],
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            data=urlencode({"grant_type": "refresh_token", "client_id": CLIENT_ID,
                            "refresh_token": refresh_token}).encode("ascii"))
        if (not isinstance(result.get("access_token"), str) or not result["access_token"]
                or not isinstance(result.get("refresh_token"), str) or not result["refresh_token"]
                or result.get("token_type") != "Bearer" or type(result.get("expires_in")) is not int
                or not 1 <= result["expires_in"] <= 600):
            raise RuntimeError("Cartogen identity refresh response is incomplete")
        return {"access_token": result["access_token"], "refresh_token": result["refresh_token"],
                "expires_in": result.get("expires_in")}

    def revoke(self, refresh_token):
        discovery = self.discovery()
        return self._request("POST", discovery["revocation_endpoint"],
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            data=urlencode({"client_id": CLIENT_ID, "token": refresh_token,
                            "token_type_hint": "refresh_token"}).encode("ascii"))

    def entitlements(self, access_token):
        """Return only the exact paid monthly QGIS AI line, or fail closed."""
        body = self._request("GET", self.issuer + "/entitlements",
                             headers={"Authorization": f"Bearer {access_token}"})
        items = body.get("entitlements")
        if not isinstance(items, list):
            raise RuntimeError("Cartogen entitlement response is invalid")
        now = time.time()
        valid = []
        for item in items:
            if not isinstance(item, dict) or item.get("product") != PRODUCT or item.get("sku") != SKU \
                    or item.get("billing_period") != "monthly":
                continue
            try:
                from datetime import datetime, timezone
                start_dt = datetime.strptime(item["period_start"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
                end_dt = datetime.strptime(item["period_end"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
                start, end = start_dt.timestamp(), end_dt.timestamp()
                included_credits, seats = item["included_credits"], item["seats"]
                if start_dt.strftime("%Y-%m-%d %H:%M:%S") != item["period_start"] or end_dt.strftime("%Y-%m-%d %H:%M:%S") != item["period_end"]:
                    continue
            except (KeyError, TypeError, ValueError, OverflowError, OSError):
                continue
            if (type(included_credits) is int and included_credits >= 0 and type(seats) is int and seats > 0
                    and start <= now < end and end > start):
                valid.append(dict(item))
        return valid
