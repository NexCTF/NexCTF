"""Tests for the auth endpoints: register, token login/logout, /me/tokens, TOTP, and OAuth."""

import hashlib
import threading
from datetime import UTC
from unittest.mock import AsyncMock, patch

import pyotp
import pytest
from fastapi import Request
from fastapi_multiauth.oauth import (
    OAuthExchangeError,
    oauth_encode_state,
)
from httpx import AsyncClient
from sqlalchemy import inspect as sa_inspect
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from nexctf import crud
from nexctf.api import device
from nexctf.api.security import (
    REAUTH_WINDOW,
    _verify_token,
    hash_password,
    verify_password,
)
from nexctf.core.config import settings
from nexctf.exceptions import CaptchaInvalidError, CaptchaRequiredError
from nexctf.model import Event, OAuthAccount, OAuthProvider, User, UserRole, UserToken
from nexctf.module import login_lock
from nexctf.schema import UserCreate
from nexctf.schema.user import LOGIN_MAX_LENGTH, AdminUserUpdate

from ..base import IDP_URLS, NULL_UUID, FakeIdP, make_team, make_user

# An address exactly LOGIN_MAX_LENGTH characters long
_LONGEST_EMAIL = f"{'a' * 64}@{'b' * 63}.{'c' * 63}.{'d' * 58}.io"


@pytest.fixture
def step_redis(mock_redis):
    """``mock_redis`` whose TOTP step claim refuses a step no newer than the last."""
    last_steps: dict[str, int] = {}

    async def _eval(_script, _numkeys, key, step, _ttl):
        if last_steps.get(key, -1) >= step:
            return 0
        last_steps[key] = step
        return 1

    mock_redis.eval = AsyncMock(side_effect=_eval)
    return mock_redis


class TestRegister:
    async def test_names_and_emails_ignore_letter_case(self, http_client):
        first = {"username": "Casey", "password": "strongpass", "email": "c@x.io"}
        assert (await http_client.post("/auth/register", json=first)).status_code == 201
        for clash in (
            {"username": "casey", "password": "strongpass", "email": "d@x.io"},
            {"username": "other", "password": "strongpass", "email": "C@X.io"},
        ):
            resp = await http_client.post("/auth/register", json=clash)
            assert resp.status_code == 409

    @pytest.mark.parametrize(
        "payload",
        [
            {"username": "   ", "password": "strongpass"},
            {"username": "u" * 33, "password": "strongpass"},
            {"username": "shortpw", "password": "1234567"},
            {"username": "alice@corp.com", "password": "strongpass"},
        ],
    )
    async def test_rejects_blank_long_or_weak_input(self, http_client, payload):
        resp = await http_client.post("/auth/register", json=payload)
        assert resp.status_code == 422

    async def test_register_success(self, http_client):
        resp = await http_client.post(
            "/auth/register",
            json={
                "username": "newuser",
                "password": "strongpass",
                "email": "new@test.com",
            },
        )
        assert resp.status_code == 201
        data = resp.json()
        assert data["data"]["username"] == "newuser"
        assert data["data"]["email"] == "new@test.com"
        assert data["data"]["is_active"] is True
        assert data["data"]["role"] == "user"

    async def test_register_without_email(self, http_client):
        resp = await http_client.post(
            "/auth/register",
            json={"username": "noumail", "password": "strongpass"},
        )
        assert resp.status_code == 201
        assert resp.json()["data"]["email"] is None

    async def test_register_duplicate_username(self, http_client):
        payload = {"username": "dupuser", "password": "pass1234"}
        resp1 = await http_client.post("/auth/register", json=payload)
        assert resp1.status_code == 201
        resp2 = await http_client.post("/auth/register", json=payload)
        assert resp2.status_code == 409

    async def test_register_conflict_message_hides_which_field(self, http_client):
        """A taken email is a 409 like a taken username, reported identically."""
        first = await http_client.post(
            "/auth/register",
            json={
                "username": "sameuser",
                "password": "pass1234",
                "email": "a@test.com",
            },
        )
        assert first.status_code == 201
        by_username = await http_client.post(
            "/auth/register",
            json={
                "username": "sameuser",
                "password": "pass1234",
                "email": "b@test.com",
            },
        )
        by_email = await http_client.post(
            "/auth/register",
            json={
                "username": "otheruser",
                "password": "pass1234",
                "email": "a@test.com",
            },
        )
        assert by_username.status_code == by_email.status_code == 409
        assert by_username.json()["message"] == by_email.json()["message"]

    async def test_register_missing_fields(self, http_client):
        resp = await http_client.post(
            "/auth/register",
            json={"username": "incomplete"},
        )
        assert resp.status_code == 422

    async def test_register_disabled(self, http_client, config_overrides):
        config_overrides["ctf.allow_registration"] = "false"
        resp = await http_client.post(
            "/auth/register",
            json={"username": "newuser", "password": "strongpass"},
        )
        assert resp.status_code == 403
        assert resp.json()["error_code"] == "AUTH-403-REG-DISABLED"

    async def test_register_captcha_required(self, http_client):
        with patch(
            "nexctf.api.routes.auth.verify_captcha",
            new_callable=AsyncMock,
            side_effect=CaptchaRequiredError,
        ):
            resp = await http_client.post(
                "/auth/register",
                json={"username": "newuser", "password": "strongpass"},
            )
        assert resp.status_code == 400
        assert resp.json()["error_code"] == "AUTH-CAPTCHA-REQUIRED"

    async def test_captcha_gate_reads_the_request_snapshot(
        self, http_client, config_overrides
    ):
        """Enabling captcha via config makes register demand a token."""
        config_overrides["captcha.enabled"] = "true"
        resp = await http_client.post(
            "/auth/register",
            json={"username": "newuser", "password": "strongpass"},
        )
        assert resp.status_code == 400
        assert resp.json()["error_code"] == "AUTH-CAPTCHA-REQUIRED"

    async def test_register_captcha_invalid(self, http_client):
        with patch(
            "nexctf.api.routes.auth.verify_captcha",
            new_callable=AsyncMock,
            side_effect=CaptchaInvalidError,
        ):
            resp = await http_client.post(
                "/auth/register",
                json={
                    "username": "newuser",
                    "password": "strongpass",
                    "captcha_token": "bad",
                },
            )
        assert resp.status_code == 400
        assert resp.json()["error_code"] == "AUTH-CAPTCHA-INVALID"

    async def test_register_then_login(self, http_client, override_db_context):
        """Registered user can immediately log in."""
        resp = await http_client.post(
            "/auth/register",
            json={"username": "freshuser", "password": "mypassword"},
        )
        assert resp.status_code == 201

        login_resp = await http_client.post(
            "/auth/token",
            data={"username": "freshuser", "password": "mypassword"},
        )
        assert login_resp.status_code == 204
        assert "NexCTF" in login_resp.cookies

    async def test_register_disabled_check_before_captcha(
        self, http_client, config_overrides
    ):
        """Registration-disabled 403 is returned before captcha is even checked."""
        config_overrides["ctf.allow_registration"] = "false"
        with patch(
            "nexctf.api.routes.auth.verify_captcha",
            new_callable=AsyncMock,
        ) as mock_captcha:
            resp = await http_client.post(
                "/auth/register",
                json={"username": "newuser", "password": "strongpass"},
            )
        assert resp.status_code == 403
        mock_captcha.assert_not_called()


class TestLogin:
    async def test_login_success(self, http_client, db_session):
        await crud.UserCrud.create(
            session=db_session,
            obj=UserCreate(
                username="logintest",
                hashed_password=hash_password("correct"),
            ),
        )
        await db_session.flush()

        resp = await http_client.post(
            "/auth/token",
            data={"username": "logintest", "password": "correct"},
        )
        assert resp.status_code == 204
        assert "NexCTF" in resp.cookies

    async def test_login_accepts_the_spelling_typed_at_registration(self, http_client):
        """A name normalised when stored still signs in as it was typed."""
        typed = "\uff2aohn"
        resp = await http_client.post(
            "/auth/register", json={"username": typed, "password": "long-enough-pw"}
        )
        assert resp.json()["data"]["username"] == "John"

        for username in (typed, "john"):
            resp = await http_client.post(
                "/auth/token",
                data={"username": username, "password": "long-enough-pw"},
            )
            assert resp.status_code == 204

    async def test_login_prefers_an_account_stored_as_typed(
        self, http_client, db_session
    ):
        """An account whose stored name predates normalisation keeps its login."""
        legacy = "\uff2aane"
        db_session.add(User(username=legacy, hashed_password=hash_password("legacy")))
        db_session.add(User(username="Jane", hashed_password=hash_password("plain")))
        await db_session.flush()

        resp = await http_client.post(
            "/auth/token", data={"username": legacy, "password": "legacy"}
        )
        assert resp.status_code == 204

    @pytest.mark.parametrize("username", ["offloop", "nobody"])
    async def test_login_hashes_off_the_event_loop(
        self, http_client, db_session, monkeypatch, username
    ):
        db_session.add(User(username="offloop", hashed_password=hash_password("pw")))
        await db_session.flush()
        threads: list[str] = []

        def spy(plain: str, hashed: str) -> bool:
            threads.append(threading.current_thread().name)
            return verify_password(plain, hashed)

        monkeypatch.setattr("nexctf.api.security.verify_password", spy)
        await http_client.post(
            "/auth/token", data={"username": username, "password": "pw"}
        )
        assert len(threads) == 1 and threads[0].startswith("argon2")

    async def test_login_ignores_username_case(self, http_client, db_session):
        db_session.add(User(username="MixedCase", hashed_password=hash_password("pw")))
        await db_session.flush()

        resp = await http_client.post(
            "/auth/token", data={"username": "mixedcase", "password": "pw"}
        )
        assert resp.status_code == 204

    @pytest.mark.parametrize(
        ("email", "typed"),
        [
            ("player@example.com", "player@example.com"),
            ("player@example.com", " Player@Example.COM "),
            (_LONGEST_EMAIL, _LONGEST_EMAIL),
        ],
    )
    async def test_login_accepts_the_email(
        self, http_client: AsyncClient, db_session: AsyncSession, email: str, typed: str
    ) -> None:
        db_session.add(
            User(username="byemail", email=email, hashed_password=hash_password("pw"))
        )
        await db_session.flush()

        resp = await http_client.post(
            "/auth/token", data={"username": typed, "password": "pw"}
        )
        assert resp.status_code == 204

    async def test_login_prefers_a_legacy_username_over_another_accounts_email(
        self, http_client: AsyncClient, db_session: AsyncSession
    ) -> None:
        db_session.add(
            User(
                username="owner",
                email="clash@example.com",
                hashed_password=hash_password("email-owner"),
            )
        )
        db_session.add(
            User(username="clash@example.com", hashed_password=hash_password("named"))
        )
        await db_session.flush()

        for password, status in (("named", 204), ("email-owner", 401)):
            resp = await http_client.post(
                "/auth/token",
                data={"username": "clash@example.com", "password": password},
            )
            assert resp.status_code == status

    async def test_login_rejects_a_login_over_the_limit(
        self, http_client: AsyncClient
    ) -> None:
        resp = await http_client.post(
            "/auth/token",
            data={"username": "a" * (LOGIN_MAX_LENGTH + 1), "password": "pw"},
        )
        assert resp.status_code == 422

    async def test_login_wrong_password(self, http_client, db_session):
        await crud.UserCrud.create(
            session=db_session,
            obj=UserCreate(
                username="wrongpw",
                hashed_password=hash_password("correct"),
            ),
        )
        await db_session.flush()

        resp = await http_client.post(
            "/auth/token",
            data={"username": "wrongpw", "password": "wrong"},
        )
        assert resp.status_code == 401
        assert resp.json()["description"] == (
            "The username, email or password is incorrect."
        )

    async def test_login_without_a_client_address_records_no_ip(
        self, http_client, db_session
    ):
        """The rate-limit placeholder never reaches the audit log as an address."""
        await crud.UserCrud.create(
            session=db_session,
            obj=UserCreate(username="noaddr", hashed_password=hash_password("right")),
        )
        await db_session.flush()

        with patch("nexctf.api.routes.auth.get_client_ip", return_value=None):
            for password in ("wrong", "right"):
                await http_client.post(
                    "/auth/token",
                    data={"username": "noaddr", "password": password},
                )

        rows = (
            await db_session.execute(
                select(Event.event_type, Event.ip).where(
                    Event.event_type.in_(("user.login", "user.login_failed"))
                )
            )
        ).all()
        assert sorted(rows) == [("user.login", None), ("user.login_failed", None)]

    @pytest.mark.parametrize("in_team", [True, False])
    async def test_login_event_records_the_team(
        self, http_client, db_session, override_db_context, in_team
    ):
        team = await make_team(db_session, "Red") if in_team else None
        user = await make_user(db_session, "teamed", team)
        user.hashed_password = hash_password("right")
        await db_session.flush()

        await http_client.post(
            "/auth/token", data={"username": "teamed", "password": "right"}
        )

        event = await db_session.scalar(
            select(Event).where(Event.event_type == "user.login")
        )
        assert event is not None
        assert event.meta["team_id"] == (str(team.id) if team else None)

    async def test_login_nonexistent_user(self, http_client):
        resp = await http_client.post(
            "/auth/token",
            data={"username": "nobody", "password": "anything"},
        )
        assert resp.status_code == 401

    async def test_login_inactive_user(self, http_client, db_session):
        user = await crud.UserCrud.create(
            session=db_session,
            obj=UserCreate(
                username="disabled",
                hashed_password=hash_password("pass"),
            ),
        )
        await db_session.flush()
        await crud.UserCrud.update(
            session=db_session,
            filters=[User.id == user.id],
            obj=AdminUserUpdate(id=user.id, is_active=False),
        )

        resp = await http_client.post(
            "/auth/token",
            data={"username": "disabled", "password": "pass"},
        )
        assert resp.status_code == 403
        assert resp.json()["error_code"] == "AUTH-403-DISABLED"

    async def test_login_inactive_user_wrong_password(self, http_client, db_session):
        user = await crud.UserCrud.create(
            session=db_session,
            obj=UserCreate(
                username="disabled",
                hashed_password=hash_password("pass"),
            ),
        )
        await db_session.flush()
        await crud.UserCrud.update(
            session=db_session,
            filters=[User.id == user.id],
            obj=AdminUserUpdate(id=user.id, is_active=False),
        )

        resp = await http_client.post(
            "/auth/token",
            data={"username": "disabled", "password": "wrong"},
        )
        assert resp.status_code == 401
        assert resp.json()["error_code"] == "AUTH-401"

    async def test_login_totp_required(self, http_client, db_session):
        secret = pyotp.random_base32()
        user = User(
            username="totp_user",
            hashed_password=hash_password("pass"),
            totp_secret=secret,
        )
        db_session.add(user)
        await db_session.flush()

        resp = await http_client.post(
            "/auth/token",
            data={"username": "totp_user", "password": "pass"},
        )
        assert resp.status_code == 403
        assert resp.json()["error_code"] == "AUTH-TOTP-REQUIRED"

    async def test_login_invalid_totp(self, http_client, db_session):
        secret = pyotp.random_base32()
        user = User(
            username="totp_bad_code",
            hashed_password=hash_password("pass"),
            totp_secret=secret,
        )
        db_session.add(user)
        await db_session.flush()

        resp = await http_client.post(
            "/auth/token",
            data={
                "username": "totp_bad_code",
                "password": "pass",
                "totp_code": "000000",
            },
        )
        assert resp.status_code == 401
        assert resp.json()["error_code"] == "AUTH-401-OTP"

    async def test_login_with_totp(self, http_client, db_session):
        secret = pyotp.random_base32()
        user = User(
            username="totp_ok",
            hashed_password=hash_password("pass"),
            totp_secret=secret,
        )
        db_session.add(user)
        await db_session.flush()

        code = pyotp.TOTP(secret).now()
        resp = await http_client.post(
            "/auth/token",
            data={"username": "totp_ok", "password": "pass", "totp_code": code},
        )
        assert resp.status_code == 204
        assert "NexCTF" in resp.cookies

    async def test_login_refuses_a_replayed_totp_code(
        self, http_client, db_session, step_redis
    ):
        secret = pyotp.random_base32()
        db_session.add(
            User(
                username="totp_replay",
                hashed_password=hash_password("pass"),
                totp_secret=secret,
            )
        )
        await db_session.flush()
        form = {
            "username": "totp_replay",
            "password": "pass",
            "totp_code": pyotp.TOTP(secret).now(),
        }

        assert (await http_client.post("/auth/token", data=form)).status_code == 204
        replay = await http_client.post("/auth/token", data=form)
        assert replay.json()["error_code"] == "AUTH-401-OTP"


class TestLogout:
    async def test_logout_unauthenticated(self, http_client):
        resp = await http_client.post("/auth/logout")
        assert resp.status_code == 204

    async def test_logout_clears_cookie(self, user_client):
        c, _ = user_client
        resp = await c.post("/auth/logout")
        assert resp.status_code == 204
        assert "NexCTF" not in c.cookies


class TestCrossOrigin:
    @pytest.mark.parametrize("site", ["cross-site", None])
    async def test_cookie_write_from_elsewhere_is_refused(self, user_client, site):
        c, _ = user_client
        if site is None:
            del c.headers["sec-fetch-site"]
        else:
            c.headers["sec-fetch-site"] = site
        resp = await c.post("/notification/read")
        assert resp.status_code == 403
        assert resp.json()["error_code"] == "AUTH-403-CROSS-ORIGIN"

    async def test_cross_site_logout_keeps_the_session(self, user_client):
        c, _ = user_client
        resp = await c.post("/auth/logout", headers={"sec-fetch-site": "cross-site"})
        assert resp.json()["error_code"] == "AUTH-403-CROSS-ORIGIN"
        assert (await c.get("/me/tokens")).status_code == 200

    async def test_cross_site_cookie_read_passes(self, user_client):
        c, _ = user_client
        resp = await c.get("/notification", headers={"sec-fetch-site": "cross-site"})
        assert resp.status_code == 200

    async def test_cors_origin_is_trusted(self, user_client):
        c, _ = user_client
        resp = await c.post(
            "/notification/read",
            headers={
                "sec-fetch-site": "cross-site",
                "origin": settings.all_cors_origins[0],
            },
        )
        assert resp.status_code == 204

    async def test_bearer_write_skips_the_check(self, user_client):
        c, _ = user_client
        create_resp = await c.post(
            "/me/tokens", json={"name": "csrf", "scopes": ["write:notification"]}
        )
        assert create_resp.status_code == 201
        raw_token = create_resp.json()["data"]["token"]

        c.cookies.clear()
        del c.headers["sec-fetch-site"]
        resp = await c.post(
            "/notification/read", headers={"Authorization": f"Bearer {raw_token}"}
        )
        assert resp.status_code == 204


class TestBearerAuth:
    async def test_bearer_token_authenticates(self, admin_client):
        c, _ = admin_client
        create_resp = await c.post(
            "/me/tokens", json={"name": "bearer-test", "scopes": ["read:token"]}
        )
        assert create_resp.status_code == 201
        raw_token = create_resp.json()["data"]["token"]

        c.cookies.clear()
        resp = await c.get(
            "/me/tokens", headers={"Authorization": f"Bearer {raw_token}"}
        )
        assert resp.status_code == 200

    async def test_bearer_user_arrives_with_its_team_loaded(
        self, user_client, db_session
    ):
        c, _ = user_client
        create_resp = await c.post(
            "/me/tokens", json={"name": "me", "scopes": ["read:profile"]}
        )
        raw_token = create_resp.json()["data"]["token"]
        request = Request({"type": "http", "headers": [], "state": {}})
        db_session.expunge_all()

        user = await _verify_token(raw_token, request=request)

        assert "team" not in sa_inspect(user).unloaded

    async def test_invalid_bearer_token_rejected(
        self, http_client, override_db_context
    ):
        resp = await http_client.get(
            "/me/tokens",
            headers={"Authorization": "Bearer nexctf_invalidtoken"},
        )
        assert resp.status_code == 401

    async def test_bearer_wrong_prefix_rejected(self, http_client):
        resp = await http_client.get(
            "/me/tokens",
            headers={"Authorization": "Bearer wrongprefix_sometoken"},
        )
        assert resp.status_code == 401


class TestTokens:
    async def test_create_token(self, admin_client):
        c, _ = admin_client
        resp = await c.post(
            "/me/tokens",
            json={"name": "test-token", "scopes": ["read:token"]},
        )
        assert resp.status_code == 201
        data = resp.json()["data"]
        assert data["name"] == "test-token"
        assert data["token"] is not None
        assert data["expires_at"] is None

    async def test_list_tokens_empty(self, admin_client):
        c, _ = admin_client
        resp = await c.get("/me/tokens")
        assert resp.status_code == 200
        data = resp.json()
        assert data["pagination"]["total_count"] == 0
        assert data["data"] == []

    async def test_list_tokens_after_create(self, admin_client):
        c, _ = admin_client
        await c.post("/me/tokens", json={"name": "tok1", "scopes": ["read:token"]})
        resp = await c.get("/me/tokens")
        assert resp.status_code == 200
        data = resp.json()
        assert data["pagination"]["total_count"] == 1
        assert data["data"][0]["name"] == "tok1"
        # Token value should not be exposed in list
        assert data["data"][0]["token"] is None

    async def test_revoke_token(self, admin_client):
        c, _ = admin_client
        create_resp = await c.post(
            "/me/tokens", json={"name": "revoke-me", "scopes": ["read:token"]}
        )
        token_id = create_resp.json()["data"]["id"]

        resp = await c.delete(f"/me/tokens/{token_id}")
        assert resp.status_code == 204

        list_resp = await c.get("/me/tokens")
        assert list_resp.json()["pagination"]["total_count"] == 0

    async def test_revoke_nonexistent_token(self, admin_client):
        c, _ = admin_client
        resp = await c.delete(f"/me/tokens/{NULL_UUID}")
        assert resp.status_code == 404

    async def test_unauthorized_access(self, http_client):
        resp = await http_client.get("/me/tokens")
        assert resp.status_code in (307, 401)


class TestTotp:
    async def test_setup_totp(self, user_client):
        c, _ = user_client
        resp = await c.post("/me/totp/setup")
        assert resp.status_code == 200
        data = resp.json()["data"]
        assert "provisioning_uri" in data
        # secret no longer round-trips to the client
        assert "secret" not in data

    async def test_setup_totp_with_a_colon_in_the_username(self, signed_in_client):
        async with signed_in_client("team:alice", "userpass", UserRole.user) as (c, _):
            resp = await c.post("/me/totp/setup")
        assert resp.status_code == 200
        totp = pyotp.parse_uri(resp.json()["data"]["provisioning_uri"])
        assert (totp.issuer, totp.name) == ("NexCTF", "team_alice")

    async def test_setup_totp_already_enabled(self, user_client, db_session):
        c, user = user_client
        secret = pyotp.random_base32()
        user.totp_secret = secret
        await db_session.flush()

        resp = await c.post("/me/totp/setup")
        assert resp.status_code == 409

    async def test_enable_totp(self, user_client, mock_redis):
        c, _user = user_client
        secret = pyotp.random_base32()
        # Simulate the secret stored server-side by the setup endpoint
        mock_redis.get = AsyncMock(return_value=secret.encode())
        code = pyotp.TOTP(secret).now()

        resp = await c.post("/me/totp/enable", json={"code": code})
        assert resp.status_code == 204

    async def test_enrolment_code_cannot_sign_in(self, user_client, step_redis):
        c, _ = user_client
        secret = pyotp.random_base32()
        step_redis.get = AsyncMock(return_value=secret.encode())
        code = pyotp.TOTP(secret).now()
        assert (await c.post("/me/totp/enable", json={"code": code})).status_code == 204

        c.cookies.clear()
        form = {"username": "test_user", "password": "userpass", "totp_code": code}
        resp = await c.post("/auth/token", data=form)
        assert resp.json()["error_code"] == "AUTH-401-OTP"

    async def test_enable_totp_invalid_code(self, user_client, mock_redis):
        c, _ = user_client
        secret = pyotp.random_base32()
        mock_redis.get = AsyncMock(return_value=secret.encode())

        resp = await c.post("/me/totp/enable", json={"code": "000000"})
        assert resp.status_code == 401

    async def test_enable_totp_no_setup(self, user_client, mock_redis):
        c, _ = user_client
        mock_redis.get = AsyncMock(return_value=None)

        resp = await c.post("/me/totp/enable", json={"code": "123456"})
        assert resp.status_code == 401

    async def test_enable_totp_already_enabled(self, user_client, db_session):
        c, user = user_client
        secret = pyotp.random_base32()
        user.totp_secret = secret
        await db_session.flush()

        resp = await c.post("/me/totp/enable", json={"code": pyotp.TOTP(secret).now()})
        assert resp.status_code == 409

    async def test_disable_totp(self, user_client, db_session):
        c, user = user_client
        secret = pyotp.random_base32()
        user.totp_secret = secret
        await db_session.flush()

        code = pyotp.TOTP(secret).now()
        resp = await c.post("/me/totp/disable", json={"code": code})
        assert resp.status_code == 204

    async def test_disable_totp_invalid_code(self, user_client, db_session):
        c, user = user_client
        secret = pyotp.random_base32()
        user.totp_secret = secret
        await db_session.flush()

        resp = await c.post("/me/totp/disable", json={"code": "000000"})
        assert resp.status_code == 401

    async def test_disable_totp_not_enabled(self, user_client):
        c, _ = user_client
        resp = await c.post("/me/totp/disable", json={"code": "123456"})
        assert resp.status_code == 409

    async def test_totp_required_on_auth(self, user_client, mock_redis):
        """Cookie session remains valid even after TOTP is enabled (re-login is not forced)."""
        c, _user = user_client
        secret = pyotp.random_base32()
        # Simulate the server-side secret stored by setup
        mock_redis.get = AsyncMock(return_value=secret.encode())
        code = pyotp.TOTP(secret).now()
        await c.post("/me/totp/enable", json={"code": code})

        resp = await c.get("/me/tokens")
        assert resp.status_code == 200


class TestPasswordReset:
    async def test_invalid_token(self, http_client, mock_redis) -> None:
        mock_redis.getdel = AsyncMock(return_value=None)
        resp = await http_client.post(
            "/auth/reset-password",
            json={"token": "bad_token", "new_password": "newpass123"},
        )
        assert resp.status_code == 400
        assert resp.json()["error_code"] == "AUTH-400-RESET-TOKEN"

    async def test_reset_updates_password(
        self, http_client, db_session, mock_redis, override_db_context
    ) -> None:
        user = User(username="resetpw", hashed_password=hash_password("oldpass"))
        db_session.add(user)
        await db_session.flush()

        token = "test_reset_token_abc"
        token_hash = hashlib.sha256(token.encode()).hexdigest()
        mock_redis.getdel = AsyncMock(return_value=f"{user.id}:0")

        resp = await http_client.post(
            "/auth/reset-password",
            json={"token": token, "new_password": "newpass123"},
        )
        assert resp.status_code == 204

        mock_redis.getdel.assert_called_once_with(f"pwd_reset:{token_hash}")

        await db_session.refresh(user)
        assert user.hashed_password is not None
        assert verify_password("newpass123", user.hashed_password)

    async def test_reset_trusts_the_browser(
        self, http_client, db_session, mock_redis, override_db_context
    ) -> None:
        user = User(username="resetdev", hashed_password=hash_password("oldpass"))
        db_session.add(user)
        await db_session.flush()
        mock_redis.getdel = AsyncMock(return_value=f"{user.id}:0")

        resp = await http_client.post(
            "/auth/reset-password",
            json={"token": "tok", "new_password": "newpass123"},
        )
        assert resp.status_code == 204
        cookie = http_client.cookies.get(
            device.device_cookie_name(user.id), path="/api/v1/auth"
        )
        await db_session.refresh(user)
        nonce, _, sig = (cookie or "").partition(".")
        assert user.session_version == 1
        assert sig == device._signature(user, nonce)

    async def test_reset_token_dies_with_the_password_it_was_for(
        self, http_client, db_session, mock_redis, override_db_context
    ) -> None:
        user = User(
            username="moved_on", hashed_password=hash_password("old"), session_version=1
        )
        db_session.add(user)
        await db_session.flush()
        mock_redis.getdel = AsyncMock(return_value=f"{user.id}:0")

        resp = await http_client.post(
            "/auth/reset-password",
            json={"token": "stale", "new_password": "newpass123"},
        )
        assert resp.json()["error_code"] == "AUTH-400-RESET-TOKEN"

    async def test_reset_invalidates_api_tokens(
        self, http_client, db_session, mock_redis
    ) -> None:
        user = User(username="hastoken", hashed_password=hash_password("pass"))
        db_session.add(user)
        await db_session.flush()

        api_token = UserToken(user_id=user.id, token_hash="fakehash123")
        db_session.add(api_token)
        await db_session.flush()

        mock_redis.getdel = AsyncMock(return_value=f"{user.id}:0")

        resp = await http_client.post(
            "/auth/reset-password",
            json={"token": "any_token", "new_password": "newpass123"},
        )
        assert resp.status_code == 204

        result = await crud.UserTokenCrud.first(
            session=db_session, filters=[UserToken.user_id == user.id]
        )
        assert result is None

    async def test_reset_is_single_use(
        self, http_client, db_session, mock_redis
    ) -> None:
        user = User(username="singleuse", hashed_password=hash_password("pass"))
        db_session.add(user)
        await db_session.flush()

        token = "single_use_token"

        # First call returns user_id, second returns None (token consumed atomically)
        mock_redis.getdel = AsyncMock(side_effect=[f"{user.id}:0", None])

        resp1 = await http_client.post(
            "/auth/reset-password",
            json={"token": token, "new_password": "password1"},
        )
        assert resp1.status_code == 204

        resp2 = await http_client.post(
            "/auth/reset-password",
            json={"token": token, "new_password": "password2"},
        )
        assert resp2.status_code == 400


class TestOAuthFlow:
    @pytest.fixture
    async def oauth_provider(self, db_session):
        provider = OAuthProvider(
            slug="test-idp",
            name="Test IdP",
            client_id="client-id",
            client_secret="client-secret",
            discovery_url="https://idp.example.com/.well-known/openid-configuration",
            scopes="openid email profile",
            is_active=True,
        )
        db_session.add(provider)
        await db_session.flush()
        return provider

    @pytest.fixture
    async def inactive_provider(self, db_session):
        provider = OAuthProvider(
            slug="inactive-idp",
            name="Inactive IdP",
            client_id="x",
            client_secret="x",
            discovery_url="https://idp.example.com/.well-known/openid-configuration",
            is_active=False,
        )
        db_session.add(provider)
        await db_session.flush()
        return provider

    async def test_authorize_redirects_to_provider(
        self, http_client, oauth_provider, idp
    ):
        resp = await idp.authorize(http_client)

        assert resp.status_code in (302, 303, 307)
        assert resp.headers["location"].startswith("https://idp.example.com/auth")
        assert idp.sent["code_challenge_method"] == "S256"
        assert {"state", "nonce", "code_challenge"} <= idp.sent.keys()
        assert "oauth_state_test-idp" in resp.headers.get("set-cookie", "")

    async def test_authorize_inactive_provider(self, http_client, inactive_provider):
        resp = await http_client.get(
            "/auth/providers/inactive-idp/authorize",
            follow_redirects=False,
        )
        assert resp.status_code == 404

    async def test_authorize_unknown_provider(self, http_client):
        resp = await http_client.get(
            "/auth/providers/does-not-exist/authorize",
            follow_redirects=False,
        )
        assert resp.status_code == 404

    async def test_callback_cookie_actually_authenticates(
        self, http_client, oauth_provider, override_db_context, idp
    ):
        """The callback must create a usable session, not just set a cookie."""
        resp = await idp.login(http_client, "session-probe-001")

        assert resp.status_code == 302
        assert (await http_client.get("/info/me")).status_code == 200

        rows = (await http_client.get("/me/sessions")).json()["data"]
        assert len(rows) == 1
        assert rows[0]["current"] is True

    async def test_callback_suffixes_a_taken_username(
        self, http_client, db_session, oauth_provider, override_db_context, idp
    ):
        """A provider username colliding with a local account must not 500."""
        db_session.add(
            User(username="taken_name", hashed_password=hash_password("localpass"))
        )
        await db_session.flush()

        resp = await idp.login(
            http_client, "collides-001", preferred_username="taken_name"
        )

        assert resp.status_code == 302
        assert "NexCTF" in resp.cookies
        created = await crud.UserCrud.first(
            session=db_session,
            filters=[User.username.startswith("taken_name-")],
        )
        assert created is not None

    @pytest.mark.parametrize("given", ["bob@corp.io", "bob\uff20corp\uff0eio"])
    async def test_callback_never_derives_an_email_shaped_username(
        self,
        http_client: AsyncClient,
        db_session: AsyncSession,
        oauth_provider: OAuthProvider,
        override_db_context: None,
        idp: FakeIdP,
        given: str,
    ) -> None:
        resp = await idp.login(http_client, "email-name-001", preferred_username=given)

        assert resp.status_code == 302
        created = await crud.UserCrud.first(
            session=db_session, filters=[User.username == "bob-corp.io"]
        )
        assert created is not None

    async def test_callback_logs_in_existing_oauth_account(
        self, http_client, db_session, oauth_provider, override_db_context, idp
    ):
        assert (await idp.login(http_client, "returning-user-001")).status_code == 302

        resp = await idp.login(http_client, "returning-user-001")

        assert resp.status_code == 302
        assert "NexCTF" in resp.cookies
        accounts = await db_session.scalars(
            select(OAuthAccount).where(OAuthAccount.subject == "returning-user-001")
        )
        assert len(accounts.all()) == 1

    async def test_callback_no_csrf_cookie_is_rejected(
        self, http_client, oauth_provider
    ):
        # Call callback without first going through /authorize (no CSRF cookie).
        resp = await http_client.get(
            "/auth/providers/test-idp/callback",
            params={"code": "code", "state": "tampered_state"},
            follow_redirects=False,
        )
        assert resp.status_code == 401

    @pytest.mark.parametrize(
        "state",
        [
            "tampered_state",
            oauth_encode_state("/", "another-browsers-token"),
        ],
    )
    async def test_callback_mismatched_state_is_rejected(
        self, http_client, oauth_provider, idp, state
    ):
        await idp.authorize(http_client)

        resp = await idp.callback(http_client, {"sub": "victim"}, state=state)

        assert resp.status_code == 401
        idp.exchange.assert_not_awaited()
        assert "NexCTF" not in resp.cookies

    async def test_callback_refuses_an_id_token_from_another_login(
        self, http_client, oauth_provider, override_db_context, idp
    ):
        await idp.authorize(http_client)
        idp.sent["nonce"] = "nonce-of-another-login"

        resp = await idp.callback(http_client, {"sub": "replayed"})

        assert resp.status_code == 502
        assert resp.json()["error_code"] == "OAUTH-502"
        assert "NexCTF" not in resp.cookies

    async def test_callback_validates_the_id_token_for_this_client(
        self, http_client, oauth_provider, override_db_context, idp
    ):
        assert (await idp.login(http_client, "aud-check")).status_code == 302
        kwargs = idp.validate.await_args.kwargs
        assert kwargs["client_id"] == "client-id"
        assert kwargs["issuer"] == IDP_URLS.issuer
        assert kwargs["jwks_uri"] == IDP_URLS.jwks_uri

    @pytest.mark.parametrize(
        "userinfo", [{"sub": "someone-else"}, {"email": "no-sub@example.com"}]
    )
    async def test_callback_refuses_userinfo_for_another_subject(
        self, http_client, oauth_provider, override_db_context, idp, userinfo
    ):
        await idp.authorize(http_client)

        resp = await idp.callback(http_client, userinfo, id_subject="id-token-sub")

        assert resp.status_code == 502
        assert "NexCTF" not in resp.cookies

    async def test_callback_without_an_id_token_is_refused(
        self, http_client, oauth_provider, override_db_context, idp
    ):
        await idp.authorize(http_client)
        idp.exchange.side_effect = lambda **_: {"access_token": "fake-access-token"}

        resp = await idp.callback(http_client, {"sub": "plain-oauth"})

        assert resp.status_code == 502
        assert "NexCTF" not in resp.cookies

    async def test_callback_failed_exchange_is_a_provider_error(
        self, http_client, oauth_provider, override_db_context, idp
    ):
        await idp.authorize(http_client)
        idp.exchange.side_effect = OAuthExchangeError("invalid_grant")

        resp = await idp.callback(http_client, {"sub": "unlucky"})

        assert resp.status_code == 502
        assert resp.json()["error_code"] == "OAUTH-502"

    async def test_authorize_refuses_a_provider_without_jwks(
        self, http_client, oauth_provider, override_db_context
    ):
        idp = FakeIdP("test-idp", IDP_URLS._replace(jwks_uri=None))

        resp = await idp.authorize(http_client)

        assert resp.status_code == 500
        assert resp.json()["error_code"] == "OAUTH-500"

    @pytest.mark.parametrize(
        ("claims", "stored"),
        [
            ({"email": "v@x.io", "email_verified": True}, "v@x.io"),
            ({"email": "u@x.io"}, None),
            ({"email": "f@x.io", "email_verified": False}, None),
        ],
    )
    async def test_callback_keeps_only_a_verified_email(
        self,
        http_client,
        db_session,
        oauth_provider,
        override_db_context,
        idp,
        claims,
        stored,
    ):
        subject = f"sub-{claims['email']}"
        assert (await idp.login(http_client, subject, **claims)).is_redirect
        account = await crud.OAuthAccountCrud.first(
            session=db_session,
            filters=[OAuthAccount.subject == subject],
            load_options=[selectinload(OAuthAccount.user)],
        )
        assert account is not None
        assert account.user.email == stored

    async def test_callback_respects_closed_registration(
        self,
        http_client,
        db_session,
        oauth_provider,
        override_db_context,
        idp,
        config_overrides: dict[str, str],
    ):
        known = User(username="known")
        db_session.add(known)
        await db_session.flush()
        db_session.add(
            OAuthAccount(user_id=known.id, provider_id=oauth_provider.id, subject="k")
        )
        await db_session.flush()
        config_overrides["ctf.allow_registration"] = "false"

        resp = await idp.login(http_client, "stranger")
        assert resp.json()["error_code"] == "AUTH-403-REG-DISABLED"
        assert (await idp.login(http_client, "k")).status_code == 302

    async def test_callback_racing_first_login_is_a_conflict(
        self, http_client, oauth_provider, override_db_context, idp
    ):
        """Two first logins for one identity collide on the unique subject."""
        clash = IntegrityError("INSERT", {}, Exception("duplicate subject"))
        with patch.object(
            crud.OAuthAccountCrud, "create", AsyncMock(side_effect=clash)
        ):
            resp = await idp.login(http_client, "racer")
        assert resp.status_code == 409

    async def test_callback_no_state_param_is_rejected(
        self, http_client, oauth_provider, idp
    ):
        await idp.authorize(http_client)
        resp = await http_client.get(
            "/auth/providers/test-idp/callback",
            params={"code": "code"},
            follow_redirects=False,
        )
        assert resp.status_code == 401

    async def test_callback_provider_denial_returns_to_the_app(
        self, http_client, oauth_provider, idp
    ):
        """A denial carries ?error= and no code — RFC 6749 §4.1.2.1."""
        await idp.authorize(http_client)

        resp = await http_client.get(
            "/auth/providers/test-idp/callback",
            params={"error": "access_denied", "state": idp.sent["state"]},
            follow_redirects=False,
        )

        assert resp.status_code == 302
        assert "NexCTF" not in resp.cookies
        # Nothing reads an error param, so none is emitted — it would otherwise
        # feed back through redirect_url and accumulate on every denial.
        assert "error=" not in resp.headers["location"]

    async def test_callback_inactive_provider(self, http_client, inactive_provider):
        resp = await http_client.get(
            "/auth/providers/inactive-idp/callback",
            params={"code": "x", "state": "x"},
            follow_redirects=False,
        )
        assert resp.status_code == 404


class TestSessionVersionInvalidation:
    """Verify that cookie sessions are invalidated after a password reset."""

    async def test_old_cookie_rejected_after_password_reset(
        self,
        client_factory,
        db_session,
        mock_redis,
        override_db_context,
    ) -> None:
        user = User(
            username="session_reset_user", hashed_password=hash_password("pass")
        )
        db_session.add(user)
        await db_session.flush()

        async with client_factory() as c:
            login_resp = await c.post(
                "/auth/token",
                data={"username": "session_reset_user", "password": "pass"},
            )
            assert login_resp.status_code == 204
            # Cookie is now bound to session_version=0
            assert "NexCTF" in c.cookies

            # Simulate a password reset that increments session_version
            mock_redis.getdel = AsyncMock(return_value=f"{user.id}:0")
            reset_resp = await c.post(
                "/auth/reset-password",
                json={"token": "any_reset_token", "new_password": "newpass123"},
            )
            assert reset_resp.status_code == 204

            # The old cookie (version=0) must now be rejected
            me_resp = await c.get("/me/tokens")
            assert me_resp.status_code == 401


class TestLoginRateLimit:
    """Verify that the login endpoint enforces the per-IP rate limit."""

    async def test_login_returns_429_when_rate_limited(
        self, http_client, mock_redis
    ) -> None:
        # Make the sliding-window counter appear above the threshold (>10)
        mock_redis.pipeline.return_value.execute = AsyncMock(
            return_value=[None, None, 11, None]
        )
        resp = await http_client.post(
            "/auth/token",
            data={"username": "anyone", "password": "anypass"},
        )
        assert resp.status_code == 429
        body = resp.json()
        assert body["error_code"] == "RATE-429"
        assert "submitting" not in body["description"]

    @pytest.mark.parametrize(
        ("path", "kwargs"),
        [
            ("/auth/token", {"data": {"username": "u", "password": "p"}}),
            (
                "/auth/register",
                {"json": {"username": "newbie", "password": "longenough1"}},
            ),
        ],
    )
    async def test_rate_limit_runs_before_the_captcha(
        self, http_client, mock_redis, config_overrides, path: str, kwargs: dict
    ) -> None:
        config_overrides["captcha.enabled"] = "true"
        config_overrides["ctf.allow_registration"] = "true"
        mock_redis.pipeline.return_value.execute = AsyncMock(
            return_value=[None, None, 99, None]
        )
        resp = await http_client.post(path, **kwargs)
        assert resp.status_code == 429

    async def test_login_returns_429_once_the_account_collected_failures(
        self, http_client, mock_redis
    ) -> None:
        mock_redis.zcount = AsyncMock(return_value=20)
        resp = await http_client.post(
            "/auth/token",
            data={"username": "Target", "password": "anypass"},
        )
        assert resp.status_code == 429
        assert mock_redis.zcount.call_args[0][0] == "rl:login_fail:target"

    async def test_password_reset_returns_429_when_rate_limited(
        self, http_client, mock_redis
    ) -> None:
        mock_redis.pipeline.return_value.execute = AsyncMock(
            return_value=[None, None, 6, None]
        )
        resp = await http_client.post(
            "/auth/reset-password",
            json={"token": "tok", "new_password": "newpass123"},
        )
        assert resp.status_code == 429


class TestDeviceCookie:
    """A browser that signed in before keeps its own failure counter."""

    @staticmethod
    def owner_client(signed_in_client):
        return signed_in_client("owner", "right", UserRole.user)

    @staticmethod
    def lock_shared_key(mock_redis) -> None:
        shared = login_lock.account_key("owner")

        async def zcount(key: str, *_: object) -> int:
            return login_lock.MAX_FAILURES if key == shared else 0

        mock_redis.zcount = AsyncMock(side_effect=zcount)

    @staticmethod
    def recorded_keys(mock_redis) -> list[str]:
        pipe = mock_redis.pipeline.return_value
        return [
            c.args[0] for c in pipe.zadd.call_args_list if "login_fail" in c.args[0]
        ]

    @staticmethod
    async def sign_in(client: AsyncClient, username: str = "owner") -> int:
        resp = await client.post(
            "/auth/token", data={"username": username, "password": "right"}
        )
        return resp.status_code

    async def test_login_sets_a_device_cookie_per_account(
        self, http_client, db_session
    ) -> None:
        owner = User(username="owner", hashed_password=hash_password("right"))
        db_session.add(owner)
        await db_session.flush()
        resp = await http_client.post(
            "/auth/token", data={"username": "owner", "password": "right"}
        )
        name = device.device_cookie_name(owner.id)
        header = next(
            h for h in resp.headers.get_list("set-cookie") if h.startswith(f"{name}=")
        )
        assert "Path=/api/v1/auth" in header and "HttpOnly" in header

    async def test_known_device_signs_in_while_the_account_is_locked(
        self, signed_in_client, mock_redis
    ) -> None:
        async with self.owner_client(signed_in_client) as (c, _):
            self.lock_shared_key(mock_redis)
            assert await self.sign_in(c) == 204

    async def test_another_account_keeps_the_first_device_cookie(
        self, signed_in_client, db_session, mock_redis
    ) -> None:
        db_session.add(User(username="second", hashed_password=hash_password("right")))
        await db_session.flush()
        async with self.owner_client(signed_in_client) as (c, _):
            assert await self.sign_in(c, "second") == 204
            self.lock_shared_key(mock_redis)
            assert await self.sign_in(c) == 204

    async def test_known_device_failures_stay_on_its_own_key(
        self, signed_in_client, mock_redis
    ) -> None:
        async with self.owner_client(signed_in_client) as (c, owner):
            await c.post("/auth/token", data={"username": "owner", "password": "no"})
        keys = self.recorded_keys(mock_redis)
        prefix = login_lock.device_key(owner.id, "")
        assert keys and all(k.startswith(prefix) for k in keys)

    @pytest.mark.parametrize(
        "typed", ["owner ", " OWNER", "ｏwner", " Owner@Example.com"]
    )
    async def test_every_spelling_counts_on_the_account_key(
        self, http_client, db_session, mock_redis, typed: str
    ) -> None:
        db_session.add(
            User(
                username="owner",
                email="owner@example.com",
                hashed_password=hash_password("right"),
            )
        )
        await db_session.flush()
        resp = await http_client.post(
            "/auth/token", data={"username": typed, "password": "wrong"}
        )
        assert resp.status_code == 401
        assert self.recorded_keys(mock_redis) == [login_lock.account_key("owner")]

    async def test_reauth_failures_stay_on_the_device_key(
        self, signed_in_client, mock_redis
    ) -> None:
        async with self.owner_client(signed_in_client) as (c, owner):
            self.lock_shared_key(mock_redis)
            resp = await c.post("/auth/reauth", json={"password": "wrong"})
        assert resp.status_code == 401
        keys = self.recorded_keys(mock_redis)
        prefix = login_lock.device_key(owner.id, "")
        assert keys and all(k.startswith(prefix) for k in keys)

    @pytest.mark.parametrize(
        ("signer", "value"),
        [
            pytest.param(None, "nonce.forged", id="forged"),
            pytest.param({"id": NULL_UUID}, "nonce.{sig}", id="other-account"),
            pytest.param({"session_version": 1}, "nonce.{sig}", id="stale-version"),
            pytest.param(None, "nonce", id="malformed"),
        ],
    )
    async def test_invalid_device_cookie_uses_the_shared_key(
        self, http_client, db_session, mock_redis, signer: dict | None, value: str
    ) -> None:
        owner = User(username="owner", hashed_password=hash_password("right"))
        db_session.add(owner)
        await db_session.flush()
        fields = {"id": owner.id, "session_version": 0, **(signer or {})}
        sig = device._signature(User(**fields), "nonce")
        http_client.cookies.set(
            device.device_cookie_name(owner.id),
            value.format(sig=sig),
            path="/api/v1/auth",
        )
        self.lock_shared_key(mock_redis)
        assert await self.sign_in(http_client) == 429


def test_non_ascii_device_cookie_is_ignored() -> None:
    user = User(id=NULL_UUID, session_version=0)
    cookie = f"{device.device_cookie_name(user.id)}=nonce.\u00e9"
    request = Request(
        {"type": "http", "headers": [(b"cookie", cookie.encode("latin-1"))]}
    )
    assert device.device_nonce(request, user) is None


class TestTokenOwnership:
    """Verify that API tokens can only be revoked by their owner."""

    async def test_cannot_revoke_another_users_token(
        self, client_factory, db_session, override_db_context
    ) -> None:
        # Create two users and log each in
        user_a = User(username="owner_a", hashed_password=hash_password("pass"))
        user_b = User(username="owner_b", hashed_password=hash_password("pass"))
        db_session.add_all([user_a, user_b])
        await db_session.flush()

        async with client_factory() as c_a, client_factory() as c_b:
            await c_a.post(
                "/auth/token", data={"username": "owner_a", "password": "pass"}
            )
            await c_b.post(
                "/auth/token", data={"username": "owner_b", "password": "pass"}
            )

            # User A creates a token
            create_resp = await c_a.post(
                "/me/tokens", json={"name": "a-token", "scopes": ["read:token"]}
            )
            assert create_resp.status_code == 201
            token_id = create_resp.json()["data"]["id"]

            # User B tries to revoke User A's token → 404 (not found under B's user_id)
            revoke_resp = await c_b.delete(f"/me/tokens/{token_id}")
            assert revoke_resp.status_code == 404

            # User A can still see and revoke their own token
            list_resp = await c_a.get("/me/tokens")
            assert list_resp.json()["pagination"]["total_count"] == 1


class TestBearerTokenExpiry:
    """Verify that expired bearer tokens are rejected."""

    async def test_expired_token_is_rejected(
        self, http_client, db_session, override_db_context
    ) -> None:
        from datetime import datetime, timedelta

        user = User(username="expiry_user", hashed_password=hash_password("pass"))
        db_session.add(user)
        await db_session.flush()

        expired_token = UserToken(
            user_id=user.id,
            token_hash=hashlib.sha256(b"nexctf_expiredtoken").hexdigest(),
            expires_at=datetime.now(UTC) - timedelta(hours=1),
        )
        db_session.add(expired_token)
        await db_session.flush()

        resp = await http_client.get(
            "/me/tokens",
            headers={"Authorization": "Bearer nexctf_expiredtoken"},
        )
        assert resp.status_code == 401


class TestOAuthLinking:
    """Verify OAuth account linking behaviour introduced in fix/security."""

    @pytest.fixture
    async def oauth_provider(self, db_session):
        provider = OAuthProvider(
            slug="link-idp",
            name="Link IdP",
            client_id="client-id",
            client_secret="secret",
            discovery_url="https://idp.example.com/.well-known/openid-configuration",
            scopes="openid",
            is_active=True,
        )
        db_session.add(provider)
        await db_session.flush()
        return provider

    async def test_email_in_userinfo_does_not_link_existing_account(
        self, client_factory, db_session, override_db_context, oauth_provider, idp
    ) -> None:
        """An OAuth provider returning an email that matches an existing local account
        must NOT silently take over that account — a new account is created instead."""
        existing = User(
            username="local_user",
            email="shared@example.com",
            hashed_password=hash_password("pass"),
        )
        db_session.add(existing)
        await db_session.flush()

        async with client_factory() as c:
            callback_resp = await idp.login(
                c, "oauth-attacker-sub", email="shared@example.com"
            )
            assert callback_resp.status_code == 302

        # The OAuth account must be linked to a *new* user, not the existing one.
        # The new account is created without the conflicting email.
        oauth_acct = await crud.OAuthAccountCrud.first(
            session=db_session,
            filters=[OAuthAccount.subject == "oauth-attacker-sub"],
        )
        assert oauth_acct is not None
        assert oauth_acct.user_id != existing.id

        new_user = await crud.UserCrud.first(
            session=db_session, filters=[User.id == oauth_acct.user_id]
        )
        assert new_user is not None
        assert new_user.email is None  # conflicting email was not assigned

    async def _sign_in(self, c, db_session, username: str):
        db_session.add(User(username=username, hashed_password=hash_password("pass")))
        await db_session.flush()
        resp = await c.post(
            "/auth/token", data={"username": username, "password": "pass"}
        )
        assert resp.status_code == 204

    async def test_link_flow_links_to_logged_in_session(
        self, signed_in_client, db_session, oauth_provider, idp
    ) -> None:
        async with signed_in_client("linker", "pass", UserRole.user) as (c, user):
            callback_resp = await idp.link(c, "new-oauth-sub-for-existing-user")
            assert callback_resp.status_code == 302
            assert "NexCTF" not in callback_resp.cookies

        oauth_acct = await crud.OAuthAccountCrud.first(
            session=db_session,
            filters=[OAuthAccount.subject == "new-oauth-sub-for-existing-user"],
        )
        assert oauth_acct is not None
        assert oauth_acct.user_id == user.id

    async def test_sign_in_flow_does_not_link_a_new_identity(
        self, signed_in_client, db_session, oauth_provider, idp
    ) -> None:
        async with signed_in_client("no_linker", "pass", UserRole.user) as (c, _):
            resp = await idp.login(c, "unlinked-sub")

        assert resp.status_code == 409
        assert resp.json()["error_code"] == "OAUTH-409-LINK-NOT-STARTED"
        assert not await crud.OAuthAccountCrud.exists(
            session=db_session, filters=[OAuthAccount.subject == "unlinked-sub"]
        )

    async def test_link_needs_a_fresh_session(
        self, signed_in_client, oauth_provider, idp
    ) -> None:
        async with signed_in_client(
            "stale_linker", "pass", UserRole.user, age=REAUTH_WINDOW + 100
        ) as (c, _):
            resp = await idp.start_link(c)

        assert resp.status_code == 401
        assert resp.json()["error_code"] == "AUTH-REAUTH-REQUIRED"

    async def test_link_flow_is_bound_to_its_initiator(
        self, client_factory, db_session, override_db_context, oauth_provider, idp
    ) -> None:
        async with client_factory() as c:
            await self._sign_in(c, db_session, "link_initiator")
            assert (await idp.start_link(c)).status_code == 200
            await c.post("/auth/logout")
            await self._sign_in(c, db_session, "link_hijacker")
            resp = await idp.callback(c, {"sub": "hijacked-sub"})

        assert resp.status_code == 401
        assert not await crud.OAuthAccountCrud.exists(
            session=db_session, filters=[OAuthAccount.subject == "hijacked-sub"]
        )

    async def test_oauth_callback_rejects_link_when_subject_belongs_to_different_user(
        self, client_factory, db_session, override_db_context, oauth_provider, idp
    ) -> None:
        """If the OAuth subject is already linked to user B and user A is logged in,
        the callback must reject with 409 rather than silently switching to user B's
        session (which would be an implicit account takeover)."""
        # user_b owns the OAuth account
        user_b = User(username="owner_b", hashed_password=hash_password("pass"))
        db_session.add(user_b)
        await db_session.flush()
        db_session.add(
            OAuthAccount(
                user_id=user_b.id,
                provider_id=oauth_provider.id,
                subject="shared-sub-conflict",
            )
        )

        # user_a is logged in
        user_a = User(username="logged_in_a", hashed_password=hash_password("pass"))
        db_session.add(user_a)
        await db_session.flush()

        async with client_factory() as c:
            await c.post(
                "/auth/token",
                data={"username": "logged_in_a", "password": "pass"},
            )

            callback_resp = await idp.login(c, "shared-sub-conflict")

            assert callback_resp.status_code == 409
            assert callback_resp.json()["error_code"] == "OAUTH-409-ALREADY-LINKED"


class TestMeOAuth:
    """Tests for GET /me/oauth (list) and DELETE /me/oauth/{id} (unlink)."""

    @pytest.fixture
    async def linked_account(self, db_session, user_client, fixture_oauth_provider):
        """Link the test user to the test provider."""
        _, user = user_client
        provider = fixture_oauth_provider[0]
        account = OAuthAccount(
            user_id=user.id,
            provider_id=provider.id,
            subject="test-subject-me-oauth",
        )
        db_session.add(account)
        await db_session.flush()
        return account

    async def test_list_empty(self, user_client: tuple[AsyncClient, User]) -> None:
        c, _ = user_client
        resp = await c.get("/me/oauth")
        assert resp.status_code == 200
        assert resp.json()["data"] == []

    async def test_list_returns_linked_accounts(
        self,
        user_client: tuple[AsyncClient, User],
        linked_account: OAuthAccount,
    ) -> None:
        c, _ = user_client
        resp = await c.get("/me/oauth")
        assert resp.status_code == 200
        data = resp.json()["data"]
        assert len(data) == 1
        assert data[0]["id"] == str(linked_account.id)
        assert data[0]["provider_slug"] == "test-idp"

    async def test_unlink_success(
        self,
        user_client: tuple[AsyncClient, User],
        linked_account: OAuthAccount,
        mock_redis,
    ) -> None:
        c, _ = user_client
        resp = await c.delete(f"/me/oauth/{linked_account.id}")
        assert resp.status_code == 204

        resp2 = await c.get("/me/oauth")
        assert resp2.json()["data"] == []

    async def test_unlink_not_found(
        self, user_client: tuple[AsyncClient, User]
    ) -> None:
        c, _ = user_client
        resp = await c.delete(f"/me/oauth/{NULL_UUID}")
        assert resp.status_code == 404

    async def test_cannot_unlink_last_provider_without_password(
        self,
        client_factory,
        db_session,
        override_db_context,
        fixture_oauth_provider,
    ) -> None:
        """User with no password cannot unlink their only OAuth provider (→ 409)."""
        provider = fixture_oauth_provider[0]

        # Create user with a password so login works, then null it to simulate
        # a password-less account (e.g. OAuth-only user).
        user = User(username="no_pass_oauth_user", hashed_password=hash_password("tmp"))
        db_session.add(user)
        await db_session.flush()

        account = OAuthAccount(
            user_id=user.id,
            provider_id=provider.id,
            subject="no-pass-subject",
        )
        db_session.add(account)
        await db_session.flush()

        async with client_factory() as c:
            resp = await c.post(
                "/auth/token",
                data={"username": "no_pass_oauth_user", "password": "tmp"},
            )
            assert resp.status_code == 204

            # Simulate a passwordless account by removing the hash post-login.
            # The session cookie remains valid; next request re-reads user from DB.
            user.hashed_password = None
            await db_session.flush()

            resp = await c.delete(f"/me/oauth/{account.id}")
            assert resp.status_code == 409
            assert resp.json()["error_code"] == "OAUTH-409-LAST"


def _forbid_request_pool(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make security.py's request-pool session context fail if opened."""
    from nexctf.api import security

    def _unavailable():
        raise AssertionError("auth opened a session on the request pool")

    monkeypatch.setattr(security, "get_db_context", _unavailable)


class TestAuthPool:
    async def test_cookie_auth_does_not_use_the_request_pool(
        self, user_client, monkeypatch
    ):
        c, _ = user_client
        _forbid_request_pool(monkeypatch)

        resp = await c.get("/info/me")

        assert resp.status_code == 200

    async def test_bearer_auth_does_not_use_the_request_pool(
        self, user_client, http_client, monkeypatch
    ):
        c, _ = user_client
        create_resp = await c.post(
            "/me/tokens", json={"name": "pool", "scopes": ["read:profile"]}
        )
        raw_token = create_resp.json()["data"]["token"]
        _forbid_request_pool(monkeypatch)

        resp = await http_client.get(
            "/info/me", headers={"Authorization": f"Bearer {raw_token}"}
        )

        assert resp.status_code == 200
