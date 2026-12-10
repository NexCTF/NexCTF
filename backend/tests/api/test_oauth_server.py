"""Tests for the OAuth2 authorization server endpoints (/oauth2/*)."""

import json
from typing import Any
from unittest.mock import AsyncMock
from urllib.parse import parse_qs, parse_qsl, urlparse
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from nexctf.api.routes.oauth_server import _verify_pkce
from nexctf.model import User
from nexctf.model.oauth_server import OAuthServerClient

_CLIENT_ID = "nexctf_testclientid"
_ADMIN_CLIENT_ID = "nexctf_adminonly"  # fixture client with allowed_roles="admin"
_CLIENT_SECRET = "test_secret"
_REDIRECT_URI = "https://app.example.com/callback"
_REDIRECT_URI_WITH_QUERY = "https://app.example.com/cb?tenant=acme"
_FX_USER1_ID = "00000000-0000-4000-8001-000000000002"  # fixture user fx_user1

# RFC 7636 Appendix B reference S256 verifier/challenge pair
_PKCE_VERIFIER = "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"
_PKCE_CHALLENGE = "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM"

# Shared code payload used across token-related tests
_CODE_PAYLOAD = json.dumps(
    {
        "client_id": _CLIENT_ID,
        "user_id": _FX_USER1_ID,
        "session_version": 0,
        "redirect_uri": _REDIRECT_URI,
        "scopes": "openid profile email",
        "state": None,
    }
)


def _stored(mock_redis: AsyncMock, prefix: str) -> list[tuple[Any, ...]]:
    """Return the positional args of each ``redis.set`` call keyed under ``prefix``."""
    return [
        c.args for c in mock_redis.set.call_args_list if c.args[0].startswith(prefix)
    ]


class TestOAuthServerMetadata:
    async def test_metadata_returns_required_fields(
        self, http_client: AsyncClient
    ) -> None:
        resp = await http_client.get("/oauth2/.well-known/oauth-authorization-server")
        assert resp.status_code == 200
        data = resp.json()
        assert "issuer" in data
        assert "authorization_endpoint" in data
        assert "token_endpoint" in data
        assert "userinfo_endpoint" in data
        assert "code" in data["response_types_supported"]
        assert "authorization_code" in data["grant_types_supported"]


class TestOAuth2Authorize:
    async def test_redirects_to_consent_page(
        self,
        http_client: AsyncClient,
        fixture_oauth_server_client: list[OAuthServerClient],
    ) -> None:
        resp = await http_client.get(
            "/oauth2/authorize",
            params={
                "client_id": _CLIENT_ID,
                "redirect_uri": _REDIRECT_URI,
                "response_type": "code",
                "scope": "openid profile",
            },
            follow_redirects=False,
        )
        assert resp.status_code == 302
        assert "/oauth/consent" in resp.headers["location"]
        assert _CLIENT_ID in resp.headers["location"]

    async def test_invalid_client_id(self, http_client: AsyncClient) -> None:
        """An unknown client is never redirected to — RFC 6749 §4.1.2.1."""
        resp = await http_client.get(
            "/oauth2/authorize",
            params={
                "client_id": "unknown_client",
                "redirect_uri": _REDIRECT_URI,
                "response_type": "code",
            },
            follow_redirects=False,
        )
        assert resp.status_code == 400
        assert resp.json()["error"] == "invalid_client"

    async def test_invalid_redirect_uri(
        self,
        http_client: AsyncClient,
        fixture_oauth_server_client: list[OAuthServerClient],
    ) -> None:
        """An unregistered redirect_uri is never redirected to either."""
        resp = await http_client.get(
            "/oauth2/authorize",
            params={
                "client_id": _CLIENT_ID,
                "redirect_uri": "https://evil.example.com/callback",
                "response_type": "code",
            },
            follow_redirects=False,
        )
        assert resp.status_code == 400
        assert resp.json()["error"] == "invalid_request"
        assert "evil.example.com" not in resp.headers.get("location", "")

    async def test_unsupported_response_type(
        self,
        http_client: AsyncClient,
        fixture_oauth_server_client: list[OAuthServerClient],
    ) -> None:
        """Once the redirect_uri is trusted, errors go back to the client."""
        resp = await http_client.get(
            "/oauth2/authorize",
            params={
                "client_id": _CLIENT_ID,
                "redirect_uri": _REDIRECT_URI,
                "response_type": "token",
                "state": "abc",
            },
            follow_redirects=False,
        )
        assert resp.status_code == 302
        location = resp.headers["location"]
        assert location.startswith(_REDIRECT_URI)
        assert "/oauth/consent" not in location
        params = dict(parse_qsl(urlparse(location).query))
        assert params["error"] == "unsupported_response_type"
        assert params["state"] == "abc"


class TestOAuth2ClientInfo:
    async def test_returns_client_and_scope_info(
        self,
        user_client: tuple[AsyncClient, User],
        fixture_oauth_server_client: list[OAuthServerClient],
    ) -> None:
        c, user = user_client
        resp = await c.get(
            "/oauth2/client-info",
            params={
                "redirect_uri": _REDIRECT_URI,
                "client_id": _CLIENT_ID,
                "scope": "openid profile",
            },
        )
        assert resp.status_code == 200
        data = resp.json()["data"]
        assert data["client_id"] == _CLIENT_ID
        assert data["client_name"] == "Test App"
        assert data["username"] == user.username
        assert "openid" in data["requested_scopes"]
        assert "profile" in data["requested_scopes"]

    async def test_unknown_scopes_filtered(
        self,
        user_client: tuple[AsyncClient, User],
        fixture_oauth_server_client: list[OAuthServerClient],
    ) -> None:
        c, _ = user_client
        resp = await c.get(
            "/oauth2/client-info",
            params={
                "redirect_uri": _REDIRECT_URI,
                "client_id": _CLIENT_ID,
                "scope": "openid unknown_scope",
            },
        )
        assert resp.status_code == 200
        scopes = resp.json()["data"]["requested_scopes"]
        assert "openid" in scopes
        assert "unknown_scope" not in scopes

    async def test_invalid_client(self, user_client: tuple[AsyncClient, User]) -> None:
        """The consent page is an app endpoint: app error contract, not RFC."""
        c, _ = user_client
        resp = await c.get(
            "/oauth2/client-info",
            params={"redirect_uri": _REDIRECT_URI, "client_id": "no_such_client"},
        )
        assert resp.status_code == 400
        body = resp.json()
        assert body["error_code"] == "OAUTH2-400-CLIENT"
        assert body["description"]

    async def test_unregistered_redirect_uri(
        self,
        user_client: tuple[AsyncClient, User],
        fixture_oauth_server_client: list[OAuthServerClient],
    ) -> None:
        c, _ = user_client
        resp = await c.get(
            "/oauth2/client-info",
            params={"client_id": _CLIENT_ID, "redirect_uri": "https://evil.example/cb"},
        )
        assert resp.status_code == 400
        assert resp.json()["error_code"] == "OAUTH2-400-REQUEST"

    async def test_requires_auth(self, http_client: AsyncClient) -> None:
        resp = await http_client.get(
            "/oauth2/client-info",
            params={"redirect_uri": _REDIRECT_URI, "client_id": _CLIENT_ID},
        )
        assert resp.status_code in (307, 401)


class TestOAuth2Approve:
    async def test_approve_returns_redirect_url(
        self,
        user_client: tuple[AsyncClient, User],
        fixture_oauth_server_client: list[OAuthServerClient],
        mock_redis,
    ) -> None:
        c, _ = user_client
        mock_redis.set = AsyncMock(return_value=True)

        resp = await c.post(
            "/oauth2/authorize/approve",
            json={
                "client_id": _CLIENT_ID,
                "redirect_uri": _REDIRECT_URI,
                "scope": "openid profile",
            },
        )
        assert resp.status_code == 200
        redirect_to = resp.json()["data"]["redirect_to"]
        assert redirect_to.startswith(_REDIRECT_URI)
        assert "code=" in redirect_to
        assert len(_stored(mock_redis, "oauth:code:")) == 1
        code = parse_qs(urlparse(redirect_to).query)["code"][0]
        assert _stored(mock_redis, "oauth:code:")[0][0] != f"oauth:code:{code}"

    async def test_approve_with_state(
        self,
        user_client: tuple[AsyncClient, User],
        fixture_oauth_server_client: list[OAuthServerClient],
        mock_redis,
    ) -> None:
        c, _ = user_client
        mock_redis.set = AsyncMock(return_value=True)

        resp = await c.post(
            "/oauth2/authorize/approve",
            json={
                "client_id": _CLIENT_ID,
                "redirect_uri": _REDIRECT_URI,
                "scope": "openid profile",
                "state": "csrf_token_abc",
            },
        )
        assert resp.status_code == 200
        redirect_to = resp.json()["data"]["redirect_to"]
        assert "state=csrf_token_abc" in redirect_to

    async def test_approve_encodes_state_in_redirect(
        self,
        user_client: tuple[AsyncClient, User],
        fixture_oauth_server_client: list[OAuthServerClient],
        mock_redis,
    ) -> None:
        # A state with '&'/'#'/space must be percent-encoded so it cannot
        # inject extra params or a fragment into the redirect querystring.
        c, _ = user_client
        mock_redis.set = AsyncMock(return_value=True)

        resp = await c.post(
            "/oauth2/authorize/approve",
            json={
                "client_id": _CLIENT_ID,
                "redirect_uri": _REDIRECT_URI,
                "scope": "openid profile",
                "state": "a b&evil=1#frag",
            },
        )
        assert resp.status_code == 200
        redirect_to = resp.json()["data"]["redirect_to"]
        assert "state=a%20b%26evil%3D1%23frag" in redirect_to
        assert "&evil=1" not in redirect_to

    async def test_approve_invalid_client(
        self, user_client: tuple[AsyncClient, User], mock_redis
    ) -> None:
        c, _ = user_client
        resp = await c.post(
            "/oauth2/authorize/approve",
            json={
                "client_id": "no_such_client",
                "redirect_uri": _REDIRECT_URI,
                "scope": "openid",
            },
        )
        assert resp.status_code == 400
        assert resp.json()["error_code"] == "OAUTH2-400-CLIENT"

    async def test_approve_invalid_redirect_uri(
        self,
        user_client: tuple[AsyncClient, User],
        fixture_oauth_server_client: list[OAuthServerClient],
        mock_redis,
    ) -> None:
        c, _ = user_client
        resp = await c.post(
            "/oauth2/authorize/approve",
            json={
                "client_id": _CLIENT_ID,
                "redirect_uri": "https://evil.example.com/callback",
                "scope": "openid",
            },
        )
        assert resp.status_code == 400
        assert resp.json()["error_code"] == "OAUTH2-400-REQUEST"

    async def test_approve_merges_into_existing_redirect_query(
        self,
        user_client: tuple[AsyncClient, User],
        fixture_oauth_server_client: list[OAuthServerClient],
        mock_redis,
    ) -> None:
        """A redirect_uri that already carries a query string stays well-formed."""
        c, _ = user_client
        mock_redis.set = AsyncMock(return_value=True)

        resp = await c.post(
            "/oauth2/authorize/approve",
            json={
                "client_id": _CLIENT_ID,
                "redirect_uri": _REDIRECT_URI_WITH_QUERY,
                "scope": "openid",
                "state": "st ate&x",
            },
        )
        assert resp.status_code == 200

        parsed = urlparse(resp.json()["data"]["redirect_to"])
        params = dict(parse_qsl(parsed.query))
        assert params["tenant"] == "acme"
        assert params["state"] == "st ate&x"
        assert params["code"]
        assert parsed.path == urlparse(_REDIRECT_URI_WITH_QUERY).path

    async def test_approve_requires_auth(
        self,
        http_client: AsyncClient,
        fixture_oauth_server_client: list[OAuthServerClient],
    ) -> None:
        resp = await http_client.post(
            "/oauth2/authorize/approve",
            json={"client_id": _CLIENT_ID, "redirect_uri": _REDIRECT_URI},
        )
        assert resp.status_code in (307, 401)


class TestOAuth2Token:
    async def test_exchange_code_for_token(
        self,
        http_client: AsyncClient,
        fixture_oauth_server_client: list[OAuthServerClient],
        fixture_user_members,
        mock_redis,
    ) -> None:
        mock_redis.getdel = AsyncMock(return_value=_CODE_PAYLOAD)
        mock_redis.set = AsyncMock(return_value=True)

        resp = await http_client.post(
            "/oauth2/token",
            data={
                "grant_type": "authorization_code",
                "code": "test_code_value",
                "redirect_uri": _REDIRECT_URI,
                "client_id": _CLIENT_ID,
                "client_secret": _CLIENT_SECRET,
            },
        )
        assert resp.status_code == 200
        data = resp.json()
        assert "access_token" in data
        assert data["token_type"] == "bearer"
        assert data["expires_in"] > 0
        assert len(_stored(mock_redis, "oauth:token:")) == 1

    async def test_a_code_dies_with_a_session_reset(
        self,
        http_client: AsyncClient,
        db_session: AsyncSession,
        fixture_oauth_server_client: list[OAuthServerClient],
        fixture_user_members,
        mock_redis,
    ) -> None:
        user = await db_session.get(User, UUID(_FX_USER1_ID))
        assert user is not None
        user.session_version += 1
        await db_session.flush()
        mock_redis.getdel = AsyncMock(return_value=_CODE_PAYLOAD)

        resp = await http_client.post(
            "/oauth2/token",
            data={
                "grant_type": "authorization_code",
                "code": "test_code_value",
                "redirect_uri": _REDIRECT_URI,
                "client_id": _CLIENT_ID,
                "client_secret": _CLIENT_SECRET,
            },
        )
        assert resp.status_code == 400
        assert resp.json()["error"] == "invalid_grant"

    async def test_invalid_code(
        self,
        http_client: AsyncClient,
        fixture_oauth_server_client: list[OAuthServerClient],
        mock_redis,
    ) -> None:
        # Default mock_redis.get returns None — simulates expired/unknown code
        resp = await http_client.post(
            "/oauth2/token",
            data={
                "grant_type": "authorization_code",
                "code": "bad_code",
                "redirect_uri": _REDIRECT_URI,
                "client_id": _CLIENT_ID,
                "client_secret": _CLIENT_SECRET,
            },
        )
        assert resp.status_code == 400
        body = resp.json()
        assert body["error"] == "invalid_grant"
        assert body["error_description"]
        # RFC 6749 §5.2 body only — never the app's ErrorResponse envelope.
        assert "message" not in body
        assert "error_code" not in body

    async def test_wrong_client_secret(
        self,
        http_client: AsyncClient,
        fixture_oauth_server_client: list[OAuthServerClient],
        mock_redis,
    ) -> None:
        resp = await http_client.post(
            "/oauth2/token",
            data={
                "grant_type": "authorization_code",
                "code": "test_code_value",
                "redirect_uri": _REDIRECT_URI,
                "client_id": _CLIENT_ID,
                "client_secret": "wrong_secret",
            },
        )
        assert resp.status_code == 401
        assert resp.json()["error"] == "invalid_client"

    async def test_role_is_rechecked_at_exchange(
        self,
        http_client: AsyncClient,
        fixture_oauth_server_client: list[OAuthServerClient],
        fixture_user_members,
        mock_redis,
    ) -> None:
        """A code for an admin-only client is refused once the user is not an admin."""
        mock_redis.getdel = AsyncMock(
            return_value=json.dumps(
                {
                    "client_id": _ADMIN_CLIENT_ID,
                    "user_id": _FX_USER1_ID,
                    "session_version": 0,
                    "redirect_uri": _REDIRECT_URI,
                    "scopes": "openid profile",
                    "state": None,
                }
            )
        )
        mock_redis.set = AsyncMock(return_value=True)

        resp = await http_client.post(
            "/oauth2/token",
            data={
                "grant_type": "authorization_code",
                "code": "test_code_value",
                "redirect_uri": _REDIRECT_URI,
                "client_id": _ADMIN_CLIENT_ID,
                "client_secret": _CLIENT_SECRET,
            },
        )
        assert resp.status_code == 403
        assert resp.json()["error"] == "access_denied"
        assert not _stored(mock_redis, "oauth:code:")

    async def test_unsupported_grant_type(
        self,
        http_client: AsyncClient,
        fixture_oauth_server_client: list[OAuthServerClient],
    ) -> None:
        resp = await http_client.post(
            "/oauth2/token",
            data={
                "grant_type": "client_credentials",
                "code": "x",
                "redirect_uri": _REDIRECT_URI,
                "client_id": _CLIENT_ID,
                "client_secret": _CLIENT_SECRET,
            },
        )
        assert resp.status_code == 400
        assert resp.json()["error"] == "unsupported_grant_type"


class TestOAuth2PKCE:
    """PKCE (RFC 7636) is optional but strictly verified when a challenge is bound."""

    def test_non_ascii_challenge_does_not_verify(self) -> None:
        assert not _verify_pkce(_PKCE_VERIFIER, "é" * 43)

    _CODE_PAYLOAD_PKCE = json.dumps(
        {
            "client_id": _CLIENT_ID,
            "user_id": _FX_USER1_ID,
            "session_version": 0,
            "redirect_uri": _REDIRECT_URI,
            "scopes": "openid profile email",
            "state": None,
            "code_challenge": _PKCE_CHALLENGE,
        }
    )

    async def test_discovery_advertises_s256(self, http_client: AsyncClient) -> None:
        resp = await http_client.get("/oauth2/.well-known/oauth-authorization-server")
        assert resp.status_code == 200
        assert "S256" in resp.json()["code_challenge_methods_supported"]

    async def test_authorize_carries_challenge_to_consent(
        self,
        http_client: AsyncClient,
        fixture_oauth_server_client: list[OAuthServerClient],
    ) -> None:
        resp = await http_client.get(
            "/oauth2/authorize",
            params={
                "client_id": _CLIENT_ID,
                "redirect_uri": _REDIRECT_URI,
                "response_type": "code",
                "code_challenge": _PKCE_CHALLENGE,
                "code_challenge_method": "S256",
            },
            follow_redirects=False,
        )
        assert resp.status_code == 302
        assert f"code_challenge={_PKCE_CHALLENGE}" in resp.headers["location"]

    async def test_authorize_rejects_non_s256_method(
        self,
        http_client: AsyncClient,
        fixture_oauth_server_client: list[OAuthServerClient],
    ) -> None:
        # 'plain' is deprecated by OAuth 2.1 and not supported by this server
        resp = await http_client.get(
            "/oauth2/authorize",
            params={
                "client_id": _CLIENT_ID,
                "redirect_uri": _REDIRECT_URI,
                "response_type": "code",
                "code_challenge": _PKCE_CHALLENGE,
                "code_challenge_method": "plain",
            },
            follow_redirects=False,
        )
        assert resp.status_code == 302
        location = resp.headers["location"]
        assert location.startswith(_REDIRECT_URI)
        assert "/oauth/consent" not in location
        assert dict(parse_qsl(urlparse(location).query))["error"] == "invalid_request"

    async def test_approve_binds_challenge_into_code(
        self,
        user_client: tuple[AsyncClient, User],
        fixture_oauth_server_client: list[OAuthServerClient],
        mock_redis,
    ) -> None:
        c, _ = user_client
        mock_redis.set = AsyncMock(return_value=True)

        resp = await c.post(
            "/oauth2/authorize/approve",
            json={
                "client_id": _CLIENT_ID,
                "redirect_uri": _REDIRECT_URI,
                "scope": "openid profile",
                "code_challenge": _PKCE_CHALLENGE,
                "code_challenge_method": "S256",
            },
        )
        assert resp.status_code == 200
        stored_payload = json.loads(_stored(mock_redis, "oauth:code:")[0][1])
        assert stored_payload["code_challenge"] == _PKCE_CHALLENGE

    async def test_approve_rejects_non_s256_method(
        self,
        user_client: tuple[AsyncClient, User],
        fixture_oauth_server_client: list[OAuthServerClient],
        mock_redis,
    ) -> None:
        c, _ = user_client
        resp = await c.post(
            "/oauth2/authorize/approve",
            json={
                "client_id": _CLIENT_ID,
                "redirect_uri": _REDIRECT_URI,
                "scope": "openid profile",
                "code_challenge": _PKCE_CHALLENGE,
                "code_challenge_method": "plain",
            },
        )
        assert resp.status_code == 400
        assert resp.json()["error_code"] == "OAUTH2-400-REQUEST"

    async def test_token_with_valid_verifier(
        self,
        http_client: AsyncClient,
        fixture_oauth_server_client: list[OAuthServerClient],
        fixture_user_members,
        mock_redis,
    ) -> None:
        mock_redis.getdel = AsyncMock(return_value=self._CODE_PAYLOAD_PKCE)
        mock_redis.set = AsyncMock(return_value=True)

        resp = await http_client.post(
            "/oauth2/token",
            data={
                "grant_type": "authorization_code",
                "code": "test_code_value",
                "redirect_uri": _REDIRECT_URI,
                "client_id": _CLIENT_ID,
                "client_secret": _CLIENT_SECRET,
                "code_verifier": _PKCE_VERIFIER,
            },
        )
        assert resp.status_code == 200
        assert "access_token" in resp.json()

    async def test_token_missing_verifier_when_bound(
        self,
        http_client: AsyncClient,
        fixture_oauth_server_client: list[OAuthServerClient],
        mock_redis,
    ) -> None:
        # A challenge was bound at authorization, so omitting the verifier must fail
        mock_redis.getdel = AsyncMock(return_value=self._CODE_PAYLOAD_PKCE)

        resp = await http_client.post(
            "/oauth2/token",
            data={
                "grant_type": "authorization_code",
                "code": "test_code_value",
                "redirect_uri": _REDIRECT_URI,
                "client_id": _CLIENT_ID,
                "client_secret": _CLIENT_SECRET,
            },
        )
        assert resp.status_code == 400
        assert resp.json()["error"] == "invalid_grant"

    async def test_token_wrong_verifier(
        self,
        http_client: AsyncClient,
        fixture_oauth_server_client: list[OAuthServerClient],
        mock_redis,
    ) -> None:
        mock_redis.getdel = AsyncMock(return_value=self._CODE_PAYLOAD_PKCE)

        resp = await http_client.post(
            "/oauth2/token",
            data={
                "grant_type": "authorization_code",
                "code": "test_code_value",
                "redirect_uri": _REDIRECT_URI,
                "client_id": _CLIENT_ID,
                "client_secret": _CLIENT_SECRET,
                "code_verifier": "wrong_verifier_padded_to_min_length_xxxxxxx",
            },
        )
        assert resp.status_code == 400
        assert resp.json()["error"] == "invalid_grant"
        # The code must be consumed even on a failed PKCE check (no retry).
        mock_redis.getdel.assert_awaited_once()

    async def test_token_verifier_without_a_bound_challenge(
        self,
        http_client: AsyncClient,
        fixture_oauth_server_client: list[OAuthServerClient],
        fixture_user_members,
        mock_redis,
    ) -> None:
        """A client that sent PKCE must not get a code that silently lost it."""
        mock_redis.getdel = AsyncMock(return_value=_CODE_PAYLOAD)
        mock_redis.set = AsyncMock(return_value=True)

        resp = await http_client.post(
            "/oauth2/token",
            data={
                "grant_type": "authorization_code",
                "code": "test_code_value",
                "redirect_uri": _REDIRECT_URI,
                "client_id": _CLIENT_ID,
                "client_secret": _CLIENT_SECRET,
                "code_verifier": _PKCE_VERIFIER,
            },
        )
        assert resp.status_code == 400
        assert resp.json()["error"] == "invalid_grant"


class TestOAuth2RoleRestriction:
    """A client's allowed_roles gates which user roles may authorize it.

    Strict membership: the user's role must be explicitly listed.
    """

    async def test_client_info_allows_permitted_role(
        self,
        admin_client: tuple[AsyncClient, User],
        fixture_oauth_server_client: list[OAuthServerClient],
    ) -> None:
        c, _ = admin_client
        resp = await c.get(
            "/oauth2/client-info",
            params={
                "redirect_uri": _REDIRECT_URI,
                "client_id": _ADMIN_CLIENT_ID,
                "scope": "openid",
            },
        )
        assert resp.status_code == 200

    async def test_client_info_rejects_disallowed_role(
        self,
        user_client: tuple[AsyncClient, User],
        fixture_oauth_server_client: list[OAuthServerClient],
    ) -> None:
        c, _ = user_client
        resp = await c.get(
            "/oauth2/client-info",
            params={
                "redirect_uri": _REDIRECT_URI,
                "client_id": _ADMIN_CLIENT_ID,
                "scope": "openid",
            },
        )
        assert resp.status_code == 403
        assert resp.json()["error_code"] == "OAUTH2-403-ROLE"

    async def test_approve_rejects_disallowed_role(
        self,
        user_client: tuple[AsyncClient, User],
        fixture_oauth_server_client: list[OAuthServerClient],
        mock_redis,
    ) -> None:
        c, _ = user_client
        mock_redis.set = AsyncMock(return_value=True)
        resp = await c.post(
            "/oauth2/authorize/approve",
            json={
                "client_id": _ADMIN_CLIENT_ID,
                "redirect_uri": _REDIRECT_URI,
                "scope": "openid",
            },
        )
        assert resp.status_code == 403
        # No authorization code may be minted for a forbidden role.
        assert not _stored(mock_redis, "oauth:code:")

    async def test_approve_allows_permitted_role(
        self,
        admin_client: tuple[AsyncClient, User],
        fixture_oauth_server_client: list[OAuthServerClient],
        mock_redis,
    ) -> None:
        c, _ = admin_client
        mock_redis.set = AsyncMock(return_value=True)
        resp = await c.post(
            "/oauth2/authorize/approve",
            json={
                "client_id": _ADMIN_CLIENT_ID,
                "redirect_uri": _REDIRECT_URI,
                "scope": "openid",
            },
        )
        assert resp.status_code == 200

    async def test_client_listing_every_role_allows_any_role(
        self,
        user_client: tuple[AsyncClient, User],
        fixture_oauth_server_client: list[OAuthServerClient],
    ) -> None:
        c, _ = user_client
        resp = await c.get(
            "/oauth2/client-info",
            params={
                "redirect_uri": _REDIRECT_URI,
                "client_id": _CLIENT_ID,
                "scope": "openid",
            },
        )
        assert resp.status_code == 200


class TestOAuth2Userinfo:
    _TOKEN_PAYLOAD = json.dumps(
        {
            "client_id": _CLIENT_ID,
            "user_id": _FX_USER1_ID,
            "session_version": 0,
            "scopes": "openid profile email roles",
        }
    )

    async def test_returns_user_claims(
        self,
        http_client: AsyncClient,
        fixture_oauth_server_client: list[OAuthServerClient],
        fixture_user_members,
        mock_redis,
    ) -> None:
        mock_redis.get = AsyncMock(return_value=self._TOKEN_PAYLOAD)

        resp = await http_client.get(
            "/oauth2/userinfo",
            headers={"Authorization": "Bearer some_opaque_token"},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert "sub" in data
        assert data["username"] == "fx_user1"
        assert data["role"] == "user"
        assert isinstance(data["email_verified"], bool)

    @pytest.mark.parametrize("verified", [True, False])
    async def test_email_is_shared_only_once_verified(
        self,
        http_client: AsyncClient,
        db_session: AsyncSession,
        fixture_oauth_server_client: list[OAuthServerClient],
        fixture_user_members,
        mock_redis,
        verified: bool,
    ) -> None:
        user = await db_session.get(User, UUID(_FX_USER1_ID))
        assert user is not None
        user.email = "player@example.com"
        user.email_verified = verified
        await db_session.flush()
        mock_redis.get = AsyncMock(return_value=self._TOKEN_PAYLOAD)

        resp = await http_client.get(
            "/oauth2/userinfo",
            headers={"Authorization": "Bearer some_opaque_token"},
        )
        data = resp.json()
        assert data["email"] == ("player@example.com" if verified else None)
        assert data["email_verified"] is verified

    async def test_scopes_narrowed_since_issue_are_withheld(
        self,
        http_client: AsyncClient,
        db_session: AsyncSession,
        fixture_oauth_server_client: list[OAuthServerClient],
        fixture_user_members,
        mock_redis,
    ) -> None:
        client = next(
            c for c in fixture_oauth_server_client if c.client_id == _CLIENT_ID
        )
        client.allowed_scopes = "openid profile"
        await db_session.flush()
        mock_redis.get = AsyncMock(return_value=self._TOKEN_PAYLOAD)

        resp = await http_client.get(
            "/oauth2/userinfo",
            headers={"Authorization": "Bearer some_opaque_token"},
        )
        data = resp.json()
        assert data["username"] == "fx_user1"
        assert data["email"] is None
        assert data["email_verified"] is None
        assert data["role"] is None

    async def test_role_is_rechecked_per_request(
        self,
        http_client: AsyncClient,
        fixture_oauth_server_client: list[OAuthServerClient],
        fixture_user_members,
        mock_redis,
    ) -> None:
        """A live token for an admin-only client stops serving a non-admin."""
        mock_redis.get = AsyncMock(
            return_value=json.dumps(
                {
                    "client_id": _ADMIN_CLIENT_ID,
                    "user_id": _FX_USER1_ID,
                    "session_version": 0,
                    "scopes": "openid profile",
                }
            )
        )

        resp = await http_client.get(
            "/oauth2/userinfo",
            headers={"Authorization": "Bearer some_opaque_token"},
        )
        assert resp.status_code == 403
        assert resp.json()["error"] == "access_denied"

    async def test_deactivated_client_invalidates_live_token(
        self,
        http_client: AsyncClient,
        db_session,
        fixture_oauth_server_client: list[OAuthServerClient],
        fixture_user_members,
        mock_redis,
    ) -> None:
        """Disabling a client kills its outstanding tokens, as invalid_token."""
        fixture_oauth_server_client[0].is_active = False
        await db_session.flush()
        mock_redis.get = AsyncMock(return_value=self._TOKEN_PAYLOAD)

        resp = await http_client.get(
            "/oauth2/userinfo",
            headers={"Authorization": "Bearer some_opaque_token"},
        )
        assert resp.status_code == 401
        assert resp.json()["error"] == "invalid_token"

    async def test_a_token_dies_with_a_session_reset(
        self,
        http_client: AsyncClient,
        db_session: AsyncSession,
        fixture_oauth_server_client: list[OAuthServerClient],
        fixture_user_members,
        mock_redis,
    ) -> None:
        user = await db_session.get(User, UUID(_FX_USER1_ID))
        assert user is not None
        user.session_version += 1
        await db_session.flush()
        mock_redis.get = AsyncMock(return_value=self._TOKEN_PAYLOAD)

        resp = await http_client.get(
            "/oauth2/userinfo",
            headers={"Authorization": "Bearer some_opaque_token"},
        )
        assert resp.status_code == 401
        assert resp.json()["error"] == "invalid_token"

    async def test_missing_bearer(self, http_client: AsyncClient) -> None:
        resp = await http_client.get("/oauth2/userinfo")
        assert resp.status_code == 401
        assert 'error="invalid_token"' in resp.headers["www-authenticate"]

    async def test_invalid_token(self, http_client: AsyncClient, mock_redis) -> None:
        # Default mock_redis.get returns None — simulates expired/unknown token
        resp = await http_client.get(
            "/oauth2/userinfo",
            headers={"Authorization": "Bearer expired_token"},
        )
        assert resp.status_code == 401
        # RFC 6750 §3: the bearer challenge carries the error code.
        assert resp.headers["www-authenticate"].startswith("Bearer ")
        assert 'error="invalid_token"' in resp.headers["www-authenticate"]
        body = resp.json()
        assert body["error"] == "invalid_token"
        assert "message" not in body

    async def test_scope_filtering_profile_only(
        self,
        http_client: AsyncClient,
        fixture_oauth_server_client: list[OAuthServerClient],
        fixture_user_members,
        mock_redis,
    ) -> None:
        payload = json.dumps(
            {
                "client_id": _CLIENT_ID,
                "user_id": _FX_USER1_ID,
                "session_version": 0,
                "scopes": "openid profile",
            }
        )
        mock_redis.get = AsyncMock(return_value=payload)

        resp = await http_client.get(
            "/oauth2/userinfo",
            headers={"Authorization": "Bearer some_opaque_token"},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["username"] == "fx_user1"
        assert data["email"] is None
        assert data["role"] is None
