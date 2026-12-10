"""Tests for /admin/user endpoints (list, get, create, update, delete)."""

import hashlib
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from nexctf.model import Team, User
from nexctf.module import login_lock

from ..base import (
    NULL_UUID,
    CreateGuardMixin,
    DeleteGuardMixin,
    GetItemGuardMixin,
    ListGuardMixin,
    UpdateGuardMixin,
    custom_field_values,
    define_custom_field,
)


class TestCreateUser(CreateGuardMixin):
    PREFIX = "/admin/user"

    async def test_create_works_with_registration_disabled(
        self,
        admin_client: tuple[AsyncClient, User],
        config_overrides: dict[str, str],
    ) -> None:
        config_overrides["ctf.allow_registration"] = "false"
        c, _ = admin_client
        resp = await c.post(
            self.PREFIX,
            json={
                "username": "made-by-admin",
                "password": "s3cret-pass",
                "role": "admin",
            },
        )
        assert resp.status_code == 201
        data = resp.json()["data"]
        assert data["username"] == "made-by-admin"
        assert data["role"] == "admin"
        # Admin hands the password over out of band, so the account is usable now.
        assert data["email_verified"] is True
        assert data["has_password"] is True

    async def test_create_duplicate_username(
        self,
        admin_client: tuple[AsyncClient, User],
        fixture_user_members: list[User],
    ) -> None:
        c, _ = admin_client
        resp = await c.post(
            self.PREFIX,
            json={
                "username": fixture_user_members[0].username,
                "password": "s3cret-pass",
            },
        )
        assert resp.status_code == 409

    async def test_create_duplicate_email(
        self,
        admin_client: tuple[AsyncClient, User],
    ) -> None:
        c, _ = admin_client
        body = {"username": "dup-a", "password": "s3cret-pass", "email": "dup@test.com"}
        assert (await c.post(self.PREFIX, json=body)).status_code == 201
        resp = await c.post(self.PREFIX, json={**body, "username": "dup-b"})
        assert resp.status_code == 409

    async def test_create_with_custom_fields(
        self, admin_client: tuple[AsyncClient, User]
    ) -> None:
        """Values sent on create land in the same transaction as the user."""
        c, _ = admin_client
        definition_id = await define_custom_field(
            c, "discord", "user", is_self_editable=False
        )

        resp = await c.post(
            self.PREFIX,
            json={
                "username": "cf-user",
                "password": "s3cret-pass",
                "custom_fields": {definition_id: "player#1"},
            },
        )
        assert resp.status_code == 201

        url = f"{self.PREFIX}/{resp.json()['data']['id']}"
        assert await custom_field_values(c, url) == {definition_id: "player#1"}

    async def test_update_round_trips_is_self_editable(
        self, admin_client: tuple[AsyncClient, User]
    ) -> None:
        """The admin edit form saves the flag through AdminCustomFieldUpdate."""
        c, _ = admin_client
        dresp = await c.post(
            "/admin/custom-field",
            json={"name": "paid", "label": "Paid", "target": "user"},
        )
        definition_id = dresp.json()["data"]["id"]

        resp = await c.put(
            f"/admin/custom-field/{definition_id}",
            json={"id": definition_id, "is_self_editable": False},
        )
        assert resp.status_code == 200
        assert resp.json()["data"]["is_self_editable"] is False


class TestListUsers(ListGuardMixin):
    PREFIX = "/admin/user"

    async def test_list_has_admin(self, admin_client: tuple[AsyncClient, User]) -> None:
        c, admin = admin_client
        resp = await c.get(self.PREFIX)
        assert resp.status_code == 200
        ids = [u["id"] for u in resp.json()["data"]]
        assert str(admin.id) in ids

    async def test_list_multiple_users(
        self,
        admin_client: tuple[AsyncClient, User],
        fixture_user_admin: list[User],
        fixture_user_members: list[User],
        fixture_user_standalone: list[User],
    ) -> None:
        c, _ = admin_client
        resp = await c.get(self.PREFIX)
        assert resp.status_code == 200
        # 4 fixture users + admin_client's own user
        assert resp.json()["pagination"]["total_count"] >= 5


class TestGetUser(GetItemGuardMixin):
    PREFIX = "/admin/user"

    async def test_get_success(
        self,
        admin_client: tuple[AsyncClient, User],
        fixture_user_members: list[User],
    ) -> None:
        c, _ = admin_client
        u = fixture_user_members[0]
        resp = await c.get(f"{self.PREFIX}/{u.id}")
        assert resp.status_code == 200
        data = resp.json()["data"]
        assert data["username"] == u.username
        assert data["role"] == "user"
        assert data["is_active"] is True

    async def test_get_not_found(self, admin_client: tuple[AsyncClient, User]) -> None:
        c, _ = admin_client
        resp = await c.get(f"{self.PREFIX}/{NULL_UUID}")
        assert resp.status_code == 404

    async def test_get_lists_live_session_ips(
        self,
        admin_client: tuple[AsyncClient, User],
        fixture_user_members: list[User],
        db_session,
    ) -> None:
        """The origin, plus the current address when it moved."""
        from datetime import UTC, datetime, timedelta

        from nexctf.model import UserSession

        u = fixture_user_members[0]
        now = datetime.now(UTC)
        db_session.add_all(
            [
                UserSession(
                    user_id=u.id,
                    sid_hash="ip-sid-moved",
                    ip="203.0.113.7",
                    last_ip="198.51.100.9",
                    last_seen_at=now,
                    expires_at=now + timedelta(days=1),
                ),
                UserSession(
                    user_id=u.id,
                    sid_hash="ip-sid-still",
                    ip="203.0.113.7",
                    last_ip="203.0.113.7",
                    last_seen_at=now - timedelta(minutes=1),
                    expires_at=now + timedelta(days=1),
                ),
            ]
        )
        await db_session.flush()

        c, _ = admin_client
        data = (await c.get(f"{self.PREFIX}/{u.id}")).json()["data"]
        assert data["ips"] == [
            {"ip": "203.0.113.7", "last_ip": "198.51.100.9"},
            {"ip": "203.0.113.7", "last_ip": "203.0.113.7"},
        ]

    async def test_get_falls_back_to_the_last_login_address(
        self,
        admin_client: tuple[AsyncClient, User],
        fixture_user_members: list[User],
        db_session,
    ) -> None:
        """With nothing live, the address is the one the user last signed in from."""
        from datetime import UTC, datetime, timedelta

        from nexctf.model import Event

        u = fixture_user_members[0]
        db_session.add_all(
            [
                Event(
                    event_type="user.login",
                    actor_id=u.id,
                    ip="203.0.113.1",
                    created_at=datetime.now(UTC) - timedelta(days=2),
                ),
                Event(
                    event_type="user.login",
                    actor_id=u.id,
                    ip="203.0.113.2",
                    created_at=datetime.now(UTC) - timedelta(hours=3),
                ),
            ]
        )
        await db_session.flush()

        c, _ = admin_client
        data = (await c.get(f"{self.PREFIX}/{u.id}")).json()["data"]
        assert data["ips"] == [{"ip": "203.0.113.2", "last_ip": "203.0.113.2"}]
        assert data["last_login_at"] is not None


class TestUpdateUser(UpdateGuardMixin):
    PREFIX = "/admin/user"

    async def test_update_username(
        self,
        admin_client: tuple[AsyncClient, User],
        fixture_user_members: list[User],
    ) -> None:
        c, _ = admin_client
        u = fixture_user_members[0]
        resp = await c.put(
            f"{self.PREFIX}/{u.id}",
            json={"id": str(u.id), "username": "new-name"},
        )
        assert resp.status_code == 200
        assert resp.json()["data"]["username"] == "new-name"

    async def test_a_legacy_long_username_survives_other_edits(
        self,
        admin_client: tuple[AsyncClient, User],
        db_session: AsyncSession,
    ) -> None:
        c, _ = admin_client
        legacy = User(username="x" * 40)
        db_session.add(legacy)
        await db_session.flush()
        resp = await c.put(
            f"{self.PREFIX}/{legacy.id}",
            json={
                "id": str(legacy.id),
                "username": f"{legacy.username} ",
                "role": "user",
            },
        )
        assert resp.status_code == 200
        assert resp.json()["data"]["username"] == "x" * 40

    async def test_a_changed_username_keeps_the_name_rules(
        self,
        admin_client: tuple[AsyncClient, User],
        fixture_user_members: list[User],
    ) -> None:
        c, _ = admin_client
        u = fixture_user_members[0]
        for name in ("y" * 33, "bob\u200b"):
            resp = await c.put(
                f"{self.PREFIX}/{u.id}", json={"id": str(u.id), "username": name}
            )
            assert resp.status_code == 422
            assert resp.json()["data"]["errors"][0]["field"] == "username"

    async def test_a_changed_username_is_normalised(
        self,
        admin_client: tuple[AsyncClient, User],
        fixture_user_members: list[User],
    ) -> None:
        c, _ = admin_client
        u = fixture_user_members[0]
        resp = await c.put(
            f"{self.PREFIX}/{u.id}",
            json={"id": str(u.id), "username": "\uff2aohn"},
        )
        assert resp.status_code == 200
        assert resp.json()["data"]["username"] == "John"

    async def test_a_body_id_never_rewrites_the_key(
        self,
        admin_client: tuple[AsyncClient, User],
        fixture_user_members: list[User],
        db_session: AsyncSession,
    ) -> None:
        c, _ = admin_client
        u = fixture_user_members[0]
        other = uuid4()
        resp = await c.put(
            f"{self.PREFIX}/{u.id}",
            json={"id": str(other), "username": "kept-key"},
        )
        assert resp.status_code == 200
        assert resp.json()["data"]["id"] == str(u.id)
        assert await db_session.get(User, other) is None

    @pytest.mark.parametrize("change", [{"role": "user"}, {"is_active": False}])
    async def test_an_admin_cannot_disarm_themselves(
        self, admin_client: tuple[AsyncClient, User], change: dict
    ) -> None:
        c, admin = admin_client
        resp = await c.put(
            f"{self.PREFIX}/{admin.id}", json={"id": str(admin.id), **change}
        )
        assert resp.status_code == 409
        assert resp.json()["error_code"] == "USER-409-SELF"

    async def test_an_admin_cannot_delete_themselves(
        self, admin_client: tuple[AsyncClient, User]
    ) -> None:
        c, admin = admin_client
        resp = await c.delete(f"{self.PREFIX}/{admin.id}")
        assert resp.status_code == 409

    async def test_update_duplicate_username(
        self,
        admin_client: tuple[AsyncClient, User],
        fixture_user_members: list[User],
    ) -> None:
        """The unique index rejects the rename as a 409, not an unhandled 500."""
        c, _ = admin_client
        taken, target = fixture_user_members[0], fixture_user_members[1]

        resp = await c.put(
            f"{self.PREFIX}/{target.id}",
            json={"id": str(target.id), "username": taken.username},
        )
        assert resp.status_code == 409

    async def test_update_role(
        self,
        admin_client: tuple[AsyncClient, User],
        fixture_user_members: list[User],
    ) -> None:
        c, _ = admin_client
        u = fixture_user_members[0]  # regular user → promote to admin
        resp = await c.put(
            f"{self.PREFIX}/{u.id}",
            json={"id": str(u.id), "role": "admin"},
        )
        assert resp.status_code == 200
        assert resp.json()["data"]["role"] == "admin"

    async def test_deactivate_user(
        self,
        admin_client: tuple[AsyncClient, User],
        fixture_user_members: list[User],
    ) -> None:
        c, _ = admin_client
        u = fixture_user_members[0]
        resp = await c.put(
            f"{self.PREFIX}/{u.id}",
            json={"id": str(u.id), "is_active": False},
        )
        assert resp.status_code == 200
        assert resp.json()["data"]["is_active"] is False

    async def test_assign_team(
        self,
        admin_client: tuple[AsyncClient, User],
        fixture_team: list[Team],
        fixture_user_admin: list[User],
    ) -> None:
        c, _ = admin_client
        t = fixture_team[0]
        u = fixture_user_admin[0]  # fx_admin — has no team_id
        resp = await c.put(
            f"{self.PREFIX}/{u.id}",
            json={"id": str(u.id), "team_id": str(t.id)},
        )
        assert resp.status_code == 200
        data = resp.json()["data"]
        assert data["team_id"] == str(t.id)
        assert data["team_name"] == t.name

    async def test_update_not_found(
        self, admin_client: tuple[AsyncClient, User]
    ) -> None:
        c, _ = admin_client
        resp = await c.put(f"{self.PREFIX}/{NULL_UUID}", json={"id": NULL_UUID})
        assert resp.status_code == 404

    async def test_update_replaces_custom_fields(
        self,
        admin_client: tuple[AsyncClient, User],
        fixture_user_members: list[User],
    ) -> None:
        """Values ride the update, and omitting them leaves them untouched."""
        c, _ = admin_client
        u = fixture_user_members[0]
        definition_id = await define_custom_field(
            c, "discord", "user", is_self_editable=False
        )
        url = f"{self.PREFIX}/{u.id}"
        body = {"id": str(u.id), "custom_fields": {definition_id: "player#1"}}
        assert (await c.put(url, json=body)).status_code == 200
        resp = await c.put(url, json={"id": str(u.id), "username": "renamed"})
        assert resp.status_code == 200

        assert await custom_field_values(c, url) == {definition_id: "player#1"}

    async def test_update_accepts_values_past_the_player_cap(
        self,
        admin_client: tuple[AsyncClient, User],
        fixture_user_members: list[User],
    ) -> None:
        """A value stored before the player cap must stay resavable."""
        c, _ = admin_client
        u = fixture_user_members[0]
        definition_id = await define_custom_field(c, "bio", "user")
        url = f"{self.PREFIX}/{u.id}"
        body = {"id": str(u.id), "custom_fields": {definition_id: "x" * 300}}
        assert (await c.put(url, json=body)).status_code == 200

    async def test_update_email_resets_verification(
        self,
        admin_client: tuple[AsyncClient, User],
        db_session: AsyncSession,
        fixture_user_members: list[User],
    ) -> None:
        """Changing a verified user's email must not carry over its verified status."""
        c, _ = admin_client
        u = fixture_user_members[0]
        u.email = "old@test.com"
        u.email_verified = True
        await db_session.flush()

        resp = await c.put(
            f"{self.PREFIX}/{u.id}",
            json={"id": str(u.id), "email": "new@test.com"},
        )
        assert resp.status_code == 200
        assert resp.json()["data"]["email_verified"] is False

        await db_session.refresh(u)
        assert u.email == "new@test.com"
        assert u.email_verified is False

    async def test_update_same_email_keeps_verification(
        self,
        admin_client: tuple[AsyncClient, User],
        db_session: AsyncSession,
        fixture_user_members: list[User],
    ) -> None:
        c, _ = admin_client
        u = fixture_user_members[0]
        u.email = "same@test.com"
        u.email_verified = True
        await db_session.flush()

        resp = await c.put(
            f"{self.PREFIX}/{u.id}",
            json={"id": str(u.id), "email": "same@test.com"},
        )
        assert resp.status_code == 200
        assert resp.json()["data"]["email_verified"] is True


class TestAdminResetTotp:
    PREFIX = "/admin/user"

    async def test_requires_admin(self, user_client: tuple[AsyncClient, User]) -> None:
        c, _ = user_client
        resp = await c.post(f"{self.PREFIX}/{NULL_UUID}/totp/reset")
        assert resp.status_code == 403

    async def test_reset_totp_clears_secret(
        self,
        admin_client: tuple[AsyncClient, User],
        db_session: AsyncSession,
        fixture_user_with_totp: list[User],
    ) -> None:
        c, _ = admin_client
        user = fixture_user_with_totp[0]

        resp = await c.post(f"{self.PREFIX}/{user.id}/totp/reset")
        assert resp.status_code == 204

        await db_session.refresh(user)
        assert user.totp_secret is None

    async def test_reset_totp_idempotent_when_not_enabled(
        self,
        admin_client: tuple[AsyncClient, User],
        fixture_user_members: list[User],
    ) -> None:
        c, _ = admin_client
        user = fixture_user_members[0]  # fx_user1 — no TOTP secret

        resp = await c.post(f"{self.PREFIX}/{user.id}/totp/reset")
        assert resp.status_code == 204

    async def test_reset_totp_not_found(
        self, admin_client: tuple[AsyncClient, User]
    ) -> None:
        c, _ = admin_client
        resp = await c.post(f"{self.PREFIX}/{NULL_UUID}/totp/reset")
        assert resp.status_code == 404


class TestAdminPasswordResetToken:
    PREFIX = "/admin/user"

    async def test_requires_admin(self, user_client: tuple[AsyncClient, User]) -> None:
        c, _ = user_client
        resp = await c.post(f"{self.PREFIX}/{NULL_UUID}/password-reset-token")
        assert resp.status_code == 403

    async def test_returns_token(
        self,
        admin_client: tuple[AsyncClient, User],
        fixture_user_members: list[User],
        mock_redis,
    ) -> None:
        c, _ = admin_client
        user = fixture_user_members[0]

        mock_redis.set = AsyncMock(return_value=True)
        resp = await c.post(f"{self.PREFIX}/{user.id}/password-reset-token")
        assert resp.status_code == 200
        token = resp.json()["data"]
        assert token and len(token) > 10

        # Confirm the hashed token was stored in redis
        token_hash = hashlib.sha256(token.encode()).hexdigest()
        mock_redis.set.assert_any_call(
            f"pwd_reset:{token_hash}", f"{user.id}:{user.session_version}", ex=3600
        )

    async def test_not_found(self, admin_client: tuple[AsyncClient, User]) -> None:
        c, _ = admin_client
        resp = await c.post(f"{self.PREFIX}/{NULL_UUID}/password-reset-token")
        assert resp.status_code == 404


class TestAdminLoginLockout:
    PREFIX = "/admin/user"

    async def test_requires_admin(self, user_client: tuple[AsyncClient, User]) -> None:
        c, _ = user_client
        resp = await c.delete(f"{self.PREFIX}/{NULL_UUID}/login-lockout")
        assert resp.status_code == 403

    async def test_not_found(self, admin_client: tuple[AsyncClient, User]) -> None:
        c, _ = admin_client
        resp = await c.delete(f"{self.PREFIX}/{NULL_UUID}/login-lockout")
        assert resp.status_code == 404

    async def test_detail_reports_the_lockout(
        self,
        admin_client: tuple[AsyncClient, User],
        fixture_user_members: list[User],
        mock_redis,
    ) -> None:
        c, _ = admin_client
        user = fixture_user_members[0]
        resp = await c.get(f"{self.PREFIX}/{user.id}")
        assert resp.json()["data"]["login_locked"] is False

        device = login_lock.device_key(user.id, "nonce")
        mock_redis.smembers = AsyncMock(return_value={device})
        mock_redis.zcount = AsyncMock(
            side_effect=lambda key, *_: login_lock.MAX_FAILURES * (key == device)
        )
        resp = await c.get(f"{self.PREFIX}/{user.id}")
        assert resp.json()["data"]["login_locked"] is True

    async def test_clears_account_and_device_counters(
        self,
        admin_client: tuple[AsyncClient, User],
        fixture_user_members: list[User],
        mock_redis,
    ) -> None:
        c, _ = admin_client
        user = fixture_user_members[0]
        device = login_lock.device_key(user.id, "nonce")
        mock_redis.smembers = AsyncMock(return_value={device})
        mock_redis.delete = AsyncMock(return_value=3)
        resp = await c.delete(f"{self.PREFIX}/{user.id}/login-lockout")
        assert resp.status_code == 204
        mock_redis.smembers.assert_awaited_once_with(login_lock.devices_key(user.id))
        mock_redis.delete.assert_awaited_once_with(
            login_lock.account_key(user.username),
            device,
            login_lock.devices_key(user.id),
        )


class TestDeleteUser(DeleteGuardMixin):
    PREFIX = "/admin/user"

    async def test_delete_success(
        self,
        admin_client: tuple[AsyncClient, User],
        fixture_user_standalone: list[User],
    ) -> None:
        c, _ = admin_client
        u = fixture_user_standalone[0]
        resp = await c.delete(f"{self.PREFIX}/{u.id}")
        assert resp.status_code == 200

        resp2 = await c.get(f"{self.PREFIX}/{u.id}")
        assert resp2.status_code == 404

    async def test_delete_takes_the_rows_the_user_owns(
        self,
        admin_client: tuple[AsyncClient, User],
        db_session: AsyncSession,
    ) -> None:
        """Tokens, OAuth links and sessions must not block deleting their owner."""
        from datetime import UTC, datetime, timedelta

        from nexctf.model import OAuthAccount, OAuthProvider, UserSession, UserToken

        c, _ = admin_client
        victim = User(username="fk_victim", hashed_password="x")
        provider = OAuthProvider(
            name="IdP",
            slug="fk-idp",
            client_id="c",
            client_secret="s",
            discovery_url="https://idp.example.com/.well-known/openid-configuration",
        )
        db_session.add_all([victim, provider])
        await db_session.flush()

        now = datetime.now(UTC)
        db_session.add_all(
            [
                UserToken(user_id=victim.id, token_hash="fk-token-hash", name="t"),
                OAuthAccount(
                    user_id=victim.id, provider_id=provider.id, subject="fk-subject"
                ),
                UserSession(
                    user_id=victim.id,
                    sid_hash="fk-sid-hash",
                    last_seen_at=now,
                    expires_at=now + timedelta(days=1),
                ),
            ]
        )
        await db_session.flush()

        assert (await c.delete(f"{self.PREFIX}/{victim.id}")).status_code == 200
        assert (await c.get(f"{self.PREFIX}/{victim.id}")).status_code == 404

    async def test_delete_not_found(
        self, admin_client: tuple[AsyncClient, User]
    ) -> None:
        c, _ = admin_client
        resp = await c.delete(f"{self.PREFIX}/{NULL_UUID}")
        assert resp.status_code == 200  # delete is idempotent


async def test_user_events_drop_the_actor_facet(
    admin_client: tuple[AsyncClient, User],
) -> None:
    c, admin = admin_client
    resp = await c.get(f"/admin/user/{admin.id}/events")
    assert resp.status_code == 200
    facets = resp.json()["filter_attributes"]
    assert "actor__username" not in facets
    assert "event_type" in facets
