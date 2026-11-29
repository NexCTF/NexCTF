"""Tests for ``manager bootstrap`` (default admin from settings)."""

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from nexctf.api.scope import grantable_scopes
from nexctf.api.security import _hash_token, verify_password
from nexctf.cli import bootstrap
from nexctf.cli.bootstrap import create_default_admin
from nexctf.core.config import settings
from nexctf.model import User, UserRole, UserToken
from tests.base import make_user


@pytest.fixture(autouse=True)
def _no_installed_plugins(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep plugins installed in the environment out of the test database."""
    monkeypatch.setattr(
        bootstrap, "full_admin_scopes", lambda: sorted(grantable_scopes(is_admin=True))
    )


@pytest.fixture
def admin_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    """Configure deterministic default-admin settings for a test."""
    monkeypatch.setattr(settings, "DEFAULT_ADMIN_USERNAME", "seed_admin")
    monkeypatch.setattr(settings, "DEFAULT_ADMIN_PASSWORD", "seed_password")
    monkeypatch.setattr(settings, "DEFAULT_ADMIN_TOKEN", "nexctf_seed_token")


async def _get_admin(session: AsyncSession) -> User | None:
    return (
        await session.execute(select(User).where(User.username == "seed_admin"))
    ).scalar_one_or_none()


async def test_creates_admin_with_token(
    db_session: AsyncSession, admin_settings: None
) -> None:
    """A fresh database gets an admin user plus a usable API token."""
    created = await create_default_admin(db_session)
    assert created is True

    admin = await _get_admin(db_session)
    assert admin is not None
    # Role must be admin: the whole point is an account with full privileges.
    assert admin.role is UserRole.admin
    # Password is stored hashed, not in plaintext, and verifies.
    assert admin.hashed_password is not None
    assert admin.hashed_password != "seed_password"
    assert verify_password("seed_password", admin.hashed_password)

    token = (
        await db_session.execute(select(UserToken).where(UserToken.user_id == admin.id))
    ).scalar_one()
    # Token is stored as a hash that matches the configured raw token, so the
    # configured value authenticates against the bearer source.
    assert token.token_hash == _hash_token("nexctf_seed_token")
    assert set(token.scopes) == grantable_scopes(is_admin=True)


async def test_is_idempotent(db_session: AsyncSession, admin_settings: None) -> None:
    """Running twice neither duplicates the user nor errors."""
    assert await create_default_admin(db_session) is True
    assert await create_default_admin(db_session) is False

    users = (
        (await db_session.execute(select(User).where(User.username == "seed_admin")))
        .scalars()
        .all()
    )
    assert len(users) == 1


async def test_no_token_creates_user_without_token(
    db_session: AsyncSession, admin_settings: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """When no token is configured the admin is created with no API token."""
    monkeypatch.setattr(settings, "DEFAULT_ADMIN_TOKEN", None)

    assert await create_default_admin(db_session) is True

    admin = await _get_admin(db_session)
    assert admin is not None
    tokens = (
        (
            await db_session.execute(
                select(UserToken).where(UserToken.user_id == admin.id)
            )
        )
        .scalars()
        .all()
    )
    assert tokens == []


async def test_rejects_token_without_prefix(
    db_session: AsyncSession, admin_settings: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A token missing the bearer prefix is rejected loudly, before any write."""
    monkeypatch.setattr(settings, "DEFAULT_ADMIN_TOKEN", "bad_token")

    with pytest.raises(ValueError, match="nexctf_"):
        await create_default_admin(db_session)

    assert await _get_admin(db_session) is None


async def test_rejects_an_email_shaped_username(
    db_session: AsyncSession, admin_settings: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "DEFAULT_ADMIN_USERNAME", "admin@corp.io")

    with pytest.raises(ValueError, match="DEFAULT_ADMIN_USERNAME"):
        await create_default_admin(db_session)

    assert (await db_session.scalars(select(User))).all() == []


async def test_no_password_creates_nothing(
    db_session: AsyncSession, admin_settings: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Without a password the admin is left to the first-run setup."""
    monkeypatch.setattr(settings, "DEFAULT_ADMIN_PASSWORD", None)
    monkeypatch.setattr(settings, "DEFAULT_ADMIN_TOKEN", None)

    assert await create_default_admin(db_session) is False
    assert await _get_admin(db_session) is None


async def test_rejects_token_without_password(
    db_session: AsyncSession, admin_settings: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An API token alone cannot create the admin."""
    monkeypatch.setattr(settings, "DEFAULT_ADMIN_PASSWORD", None)

    with pytest.raises(ValueError, match="DEFAULT_ADMIN_PASSWORD"):
        await create_default_admin(db_session)


async def test_token_without_password_is_fine_once_the_admin_exists(
    db_session: AsyncSession, admin_settings: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An upgraded instance keeping only DEFAULT_ADMIN_TOKEN still boots."""
    await make_user(db_session, "seed_admin", role=UserRole.admin)
    monkeypatch.setattr(settings, "DEFAULT_ADMIN_PASSWORD", None)

    assert await create_default_admin(db_session) is False


async def test_skips_a_taken_username(
    db_session: AsyncSession, admin_settings: None
) -> None:
    """A non-admin already holding the username leaves the admin to setup."""
    await make_user(db_session, "Seed_Admin")

    assert await create_default_admin(db_session) is False
    users = (await db_session.scalars(select(User))).all()
    assert [(u.username, u.role) for u in users] == [("Seed_Admin", UserRole.user)]
