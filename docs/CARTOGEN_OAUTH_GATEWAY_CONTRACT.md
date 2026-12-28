# Cartogen OAuth and gateway contract

This is the QGIS-side contract derived from website PRs [#10](https://github.com/http-solution/http-solution-website/pull/10) and [#11](https://github.com/http-solution/http-solution-website/pull/11), plus the LiteLLM configuration currently in `service/gateway/litellm_config.yaml`. It records the request boundary for the gateway work; it does not configure billing, assign commercial values, or activate an entitlement.

## QGIS to the identity issuer

The issuer is `https://<portal-host>/wp-json/cartogen-identity/v1`. QGIS requests:

| Request | Authentication | Expected response |
| --- | --- | --- |
| `GET {issuer}/.well-known/openid-configuration` | None | `issuer`, `authorization_endpoint`, `token_endpoint`, `jwks_uri`, `revocation_endpoint`, and PKCE S256 support. QGIS requires HTTPS endpoints and an exact issuer match. |
| Browser `GET {authorization_endpoint}` | Existing WordPress browser login | Query: `client_id=cartogen-qgis`, `response_type=code`, `scope=openid profile cartogen.ai`, ephemeral loopback `redirect_uri=http://127.0.0.1:{port}/cartogen/callback`, random `state`, random `nonce`, `code_challenge`, `code_challenge_method=S256`. The issuer allows IPv4 or IPv6 loopback. |
| `POST {token_endpoint}` | Public client; no secret | Form fields `grant_type=authorization_code`, `client_id`, one-time `code`, exact `redirect_uri`, and `code_verifier`. Response includes bearer `access_token`, `expires_in=600`, opaque rotating `refresh_token`, and signed RS256 `id_token`. The ID token audience is `cartogen-qgis`; QGIS validates signature, issuer, audience, nonce and expiry using JWKS. |
| `POST {token_endpoint}` refresh | Public client; no secret | Form fields `grant_type=refresh_token`, `client_id`, and current `refresh_token`. Replace both access and refresh token values after every successful rotation. Replay invalidates the refresh family. |
| `POST {revocation_endpoint}` | Public client; no secret | Form fields `client_id`, `token`, `token_type_hint=refresh_token`. Revocation ends the refresh family; an already-issued access token can remain valid for up to ten minutes. |
| `GET {issuer}/entitlements` | `Authorization: Bearer <access_token>` | `{"entitlements":[...]}`. Only a current `product=cartogen.qgis.ai`, `sku=CARTOGEN-QGIS-AI-MONTHLY`, `billing_period=monthly` entry is relevant. Its `period_start` and `period_end` are UTC strings; `included_credits` and `seats` are integers. Empty results and HTTP/authority errors confer no access. |

## QGIS to the gateway

The existing QGIS Cartogen client and `service/gateway/litellm_config.yaml` describe the OpenAI-compatible surface:

| Request | QGIS request shape | Expected response shape |
| --- | --- | --- |
| `GET {gateway}/v1/models` | `Authorization: Bearer <credential>` | `{"data":[{"id":"..."}]}`; QGIS filters IDs to chat models. |
| `POST {gateway}/v1/chat/completions` | `Authorization: Bearer <credential>`, JSON `{"model":"...","messages":[...],"max_tokens":...}` plus optional `tools`. | OpenAI-compatible `{"choices":[{"message":...}],"usage":...}`. |

For the paid OAuth path, `<credential>` must be the current identity `access_token`, not a Stripe token, WordPress cookie, refresh token, client secret, or persisted API key. QGIS must rotate the refresh token via the issuer before use when necessary. The gateway must independently validate `typ=at+jwt`, issuer, `aud=cartogen-gateway`, scope, signature and time claims, then request `{issuer}/entitlements` with that same access token for each protected model operation. It must deny empty entitlements, a missing exact QGIS monthly line, any identity/authority error, or an unavailable issuer. The QGIS entitlement helper performs a direct read for account status only; that result is not a gateway authorization decision and must not be cached as authority.

## Current evidence and mismatches

- PR #10's discovery, browser authorize, token, JWKS and revocation routes define the native OAuth flow above. PR #11's `/entitlements` route defines the exact product, SKU and monthly-period authority.
- The QGIS repository has a client model-list and chat-completions shape, but its current provider describes a LiteLLM virtual key and its account dialog still uses the older account-cookie/password flow. The new identity client is an isolated protocol seam; the account dialog and provider selection are not switched over in this change.
- The current LiteLLM YAML has only its master key and provider configuration. It contains no OAuth/JWKS validation, paid entitlement check, or per-operation entitlement lookup. Plain LiteLLM normally expects a gateway virtual key. The gateway worker must confirm the authentication adapter and error/response semantics before QGIS can route a paid OAuth token through it.
- PR #11 intentionally leaves product commercial fields unset/inactive until an owner supplies approved configuration. This work does not set prices, seed a saleable product, activate billing, or create an entitlement.
