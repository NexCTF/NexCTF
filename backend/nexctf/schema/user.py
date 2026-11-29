from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi_toolsets.schemas import PydanticBase
from pydantic import (
    AfterValidator,
    BeforeValidator,
    EmailStr,
    Field,
    StringConstraints,
)

from nexctf.enums import ClientCategory, ClientSource
from nexctf.model import UserRole
from nexctf.schema.custom_field import (
    AdminCustomFieldValueRead,
    AdminCustomFieldValuesInput,
    CustomFieldValuesInput,
    EditableCustomField,
)
from nexctf.schema.team import Link, LinkListInput
from nexctf.util.text import NormalizedName, looks_like_email

USERNAME_MAX_LENGTH = 32
# Fits a username or the longest email address email-validator accepts
LOGIN_MAX_LENGTH = 254
_USERNAME_BOUNDS = StringConstraints(
    strip_whitespace=True, min_length=1, max_length=USERNAME_MAX_LENGTH
)


def _refuse_email(value: str) -> str:
    """Refuse a username shaped like an email address."""
    if looks_like_email(value):
        raise ValueError("usernames cannot look like an email address")
    return value


_NOT_EMAIL = AfterValidator(_refuse_email)
# A name that may predate normalisation: bounded, otherwise as-is
StoredUsername = Annotated[str, _USERNAME_BOUNDS, _NOT_EMAIL]
Username = Annotated[str, _USERNAME_BOUNDS, NormalizedName, _NOT_EMAIL]
NewPassword = Annotated[str, Field(min_length=8, max_length=256)]
OptionalName = Annotated[
    Annotated[str, Field(max_length=64)] | None,
    BeforeValidator(lambda v: (v.strip() or None) if isinstance(v, str) else v),
]
TokenScopes = Annotated[
    list[Annotated[str, Field(max_length=64)]], Field(max_length=64)
]


class AdminUserUpdate(PydanticBase):
    id: UUID
    username: StoredUsername | None = None
    email: str | None = None
    is_active: bool | None = None
    role: UserRole | None = None
    team_id: UUID | None = None
    links: LinkListInput | None = None


class AdminUserUpdateRequest(AdminUserUpdate):
    # Checked as a Username only when it differs from the stored name
    username: Annotated[str, Field(max_length=1024)] | None = None
    # None leaves the user's values untouched; a dict replaces them all
    custom_fields: AdminCustomFieldValuesInput | None = None


class AccountCreate(PydanticBase):
    """A new account's username, password and optional email."""

    username: Username
    password: NewPassword
    email: EmailStr | None = None


class AdminUserCreate(AccountCreate):
    role: UserRole = UserRole.user
    team_id: UUID | None = None
    custom_fields: AdminCustomFieldValuesInput = {}


class PublicRegisterRequest(AccountCreate):
    captcha_token: str | None = None


class PublicUserRead(PydanticBase):
    id: UUID
    username: str
    email: str | None
    email_verified: bool = False
    role: str
    is_active: bool
    team_id: UUID | None = None
    team_name: str | None = None
    totp_enabled: bool = False
    has_password: bool = False
    links: list[Link] = []


class AdminUserUpdateRead(PublicUserRead):
    sessions_revoked: bool = False


class AdminUserIpRead(PydanticBase):
    ip: str | None
    last_ip: str | None


class AdminUserDetailRead(PublicUserRead):
    # Addresses the account is reached from, most recently active first
    ips: list[AdminUserIpRead] = []
    last_login_at: datetime | None = None
    custom_field_values: list[AdminCustomFieldValueRead] = []
    # The shared sign-in counter, or one of the known browsers, is locked
    login_locked: bool = False


class PublicApiTokenCreate(PydanticBase):
    name: OptionalName = None
    expires_at: datetime | None = None
    scopes: TokenScopes


class PublicApiTokenRead(PydanticBase):
    id: UUID
    name: str | None
    expires_at: datetime | None
    last_used_at: datetime | None = None
    scopes: list[str]
    created_at: datetime
    # Only populated on creation
    token: str | None = None


class UserSessionRead(PydanticBase):
    id: UUID
    ip: str | None
    last_ip: str | None
    user_agent: str | None
    last_seen_at: datetime
    # True for the session making the request
    current: bool


class AdminAddressAccountRead(PydanticBase):
    user_id: UUID
    username: str
    team_id: UUID | None
    team_name: str | None
    session_count: int
    last_seen_at: datetime
    user_agent: str | None
    # True when a session was opened from this address, not merely reached it
    opened_here: bool


class AdminSharedAddressRead(PydanticBase):
    ip: str
    account_count: int
    session_count: int
    # True when every account on the address belongs to one team
    same_team: bool
    # Distinct teams on the address, teamless accounts excluded
    team_count: int
    last_seen_at: datetime
    accounts: list[AdminAddressAccountRead]


class AdminSessionOverviewRead(PydanticBase):
    # Totals cover the whole window, not only the listed addresses
    session_count: int
    account_count: int
    address_count: int
    shared_address_count: int
    cross_team_address_count: int
    addresses: list[AdminSharedAddressRead]


class AdminFailedLoginUsernameRead(PydanticBase):
    username: str
    # Set when the attempted username matched an account
    user_id: UUID | None
    attempt_count: int
    last_attempt_at: datetime


class AdminFailedLoginAddressRead(PydanticBase):
    ip: str
    attempt_count: int
    # Distinct usernames tried from the address
    username_count: int
    # Of those, the ones that matched an account
    known_username_count: int
    last_attempt_at: datetime
    # Capped per address: existing accounts first, then the most tried
    usernames: list[AdminFailedLoginUsernameRead]


class AdminFailedLoginOverviewRead(PydanticBase):
    # Totals cover the whole window, not only the listed addresses
    attempt_count: int
    address_count: int
    # Addresses where more than one username was tried
    spray_address_count: int
    addresses: list[AdminFailedLoginAddressRead]


class AdminUserClientRead(PydanticBase):
    id: UUID
    user_agent: str
    category: ClientCategory
    source: ClientSource
    token_name: str | None
    signature_agent: str | None
    platform_mismatch: bool
    first_seen_at: datetime
    last_seen_at: datetime


class AdminClientSightingRead(AdminUserClientRead):
    user_id: UUID
    username: str
    # Team of the user when the client was last seen
    team_id: UUID | None
    team_name: str | None


class AdminClientSummaryRead(PydanticBase):
    client_count: int
    account_count: int
    ai_account_count: int
    automation_account_count: int
    token_account_count: int


class UserCreate(PydanticBase):
    username: str
    email: str | None = None
    hashed_password: str | None = None
    email_verified: bool = False
    role: UserRole = UserRole.user
    team_id: UUID | None = None


class UserTokenCreate(PydanticBase):
    user_id: UUID
    token_hash: str
    name: str | None = None
    expires_at: datetime | None = None
    scopes: list[str] = []


class UserTotpUpdate(PydanticBase):
    id: UUID | None = None
    totp_secret: str | None = None


class UserPasswordUpdate(PydanticBase):
    id: UUID | None = None
    hashed_password: str | None = None
    session_version: int | None = None


class UserLinksUpdate(PydanticBase):
    id: UUID | None = None
    links: list[Link]


class UserTeamUpdate(PydanticBase):
    team_id: UUID | None


class PasswordResetRequest(PydanticBase):
    token: str
    new_password: NewPassword


class PasswordChangeRequest(PydanticBase):
    current_password: str
    new_password: NewPassword


class ReauthRequest(PydanticBase):
    password: str | None = None
    totp_code: str | None = None


class ForgotPasswordRequest(PydanticBase):
    email: EmailStr


class EmailVerifyRequest(PydanticBase):
    token: str


class ResendVerificationRequest(PydanticBase):
    email: EmailStr


class UserEmailVerifiedUpdate(PydanticBase):
    id: UUID | None = None
    email_verified: bool = True


class TotpSetupResponse(PydanticBase):
    provisioning_uri: str


class TotpEnableRequest(PydanticBase):
    code: str


class TotpDisableRequest(PydanticBase):
    code: str


class MyProfileUpdate(PydanticBase):
    """Full replacement of the user fields a player may edit."""

    links: LinkListInput = []
    custom_fields: CustomFieldValuesInput = {}


class MyProfileRead(PydanticBase):
    links: list[Link] = []
    custom_fields: list[EditableCustomField] = []
