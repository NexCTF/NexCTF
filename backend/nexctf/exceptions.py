"""Domain-specific API exceptions for NexCTF."""

from uuid import UUID

from fastapi import HTTPException
from fastapi_toolsets.exceptions import ApiException
from fastapi_toolsets.schemas import ApiError


class SolutionTimeoutError(Exception):
    """Raised by ``Solution.verify`` when matching exceeds its time budget."""

    def __init__(self, solution_id: UUID | None, pattern: str | None = None) -> None:
        self.solution_id = solution_id
        self.pattern = pattern
        super().__init__(f"Solution {solution_id} timed out during verify")


class AuthError(ApiException, abstract=True):
    """Base for authentication and registration errors."""


class InvalidCredentialsError(AuthError):
    api_error = ApiError(
        code=401,
        msg="Invalid credentials",
        desc="The username or password is incorrect.",
        err_code="AUTH-401",
    )


class InvalidLoginError(InvalidCredentialsError):
    """Wrong username, email or password at sign-in."""

    api_error = ApiError(
        code=401,
        msg="Invalid credentials",
        desc="The username, email or password is incorrect.",
        err_code="AUTH-401",
    )


class ReauthRequiredError(AuthError):
    api_error = ApiError(
        code=401,
        msg="Re-authentication required",
        desc="Confirm your identity again to continue.",
        err_code="AUTH-REAUTH-REQUIRED",
    )


class AccountDisabledError(AuthError):
    api_error = ApiError(
        code=403,
        msg="Account disabled",
        desc="Your account has been disabled. Contact an administrator.",
        err_code="AUTH-403-DISABLED",
    )


class RegistrationDisabledError(AuthError):
    api_error = ApiError(
        code=403,
        msg="Registration disabled",
        desc="New user registration is currently disabled.",
        err_code="AUTH-403-REG-DISABLED",
    )


class InvalidResetTokenError(AuthError):
    api_error = ApiError(
        code=400,
        msg="Invalid reset token",
        desc="The password reset token is invalid or has expired.",
        err_code="AUTH-400-RESET-TOKEN",
    )


class EmailRequiredError(AuthError):
    api_error = ApiError(
        code=400,
        msg="Email required",
        desc="An email address is required to register.",
        err_code="AUTH-400-EMAIL-REQUIRED",
    )


class InvalidVerificationTokenError(AuthError):
    api_error = ApiError(
        code=400,
        msg="Invalid verification token",
        desc="The email verification token is invalid or has expired.",
        err_code="AUTH-400-VERIFY-TOKEN",
    )


class EmailNotVerifiedError(AuthError):
    api_error = ApiError(
        code=403,
        msg="Email not verified",
        desc="Please verify your email address before logging in.",
        err_code="AUTH-403-EMAIL-NOT-VERIFIED",
    )


class CrossOriginRequestError(AuthError):
    api_error = ApiError(
        code=403,
        msg="Cross-origin request refused",
        desc="This request must come from this site.",
        err_code="AUTH-403-CROSS-ORIGIN",
    )


class SetupError(ApiException, abstract=True):
    """Base for first-run setup errors."""


class SetupRequiredError(SetupError):
    """The API is closed until the first admin exists."""

    api_error = ApiError(
        code=403,
        msg="Setup required",
        desc="This instance has no administrator yet. Finish the setup first.",
        err_code="SETUP-403-REQUIRED",
    )


class InvalidSetupTokenError(SetupError):
    """The setup token is wrong or was already used."""

    api_error = ApiError(
        code=403,
        msg="Invalid setup token",
        desc="The setup token is wrong or no longer valid. Run `manager bootstrap --new-link` for a new one.",
        err_code="SETUP-403-TOKEN",
    )


class SetupCompletedError(SetupError):
    """An admin exists, so the first-run setup is closed."""

    api_error = ApiError(
        code=409,
        msg="Setup completed",
        desc="This instance already has an administrator.",
        err_code="SETUP-409-DONE",
    )


class TotpError(ApiException, abstract=True):
    """Base for TOTP / two-factor authentication errors."""


class TotpRequiredError(TotpError):
    api_error = ApiError(
        code=403,
        msg="Two-factor authentication required",
        desc="Please enter your TOTP code to continue.",
        err_code="AUTH-TOTP-REQUIRED",
    )


class InvalidOtpError(TotpError):
    api_error = ApiError(
        code=401,
        msg="Invalid OTP code",
        desc="The one-time password is incorrect or has expired.",
        err_code="AUTH-401-OTP",
    )


class TotpAlreadyEnabledError(TotpError):
    api_error = ApiError(
        code=409,
        msg="TOTP already enabled",
        desc="Two-factor authentication is already active on this account.",
        err_code="TOTP-409-ENABLED",
    )


class TotpNotEnabledError(TotpError):
    api_error = ApiError(
        code=409,
        msg="TOTP not enabled",
        desc="Two-factor authentication is not active on this account.",
        err_code="TOTP-409-DISABLED",
    )


class TokenScopeError(ApiException, abstract=True):
    """Base for API-token permission errors."""


class SelfLockoutError(ApiException):
    api_error = ApiError(
        code=409,
        msg="Cannot lock yourself out",
        desc="Ask another admin to demote, disable or delete your account.",
        err_code="USER-409-SELF",
    )


class TokenLimitError(TokenScopeError):
    api_error = ApiError(
        code=409,
        msg="Too many API tokens",
        desc="Revoke an API token before creating another one.",
        err_code="TOKEN-409-LIMIT",
    )


class InsufficientScopeError(TokenScopeError):
    api_error = ApiError(
        code=403,
        msg="Insufficient token scope",
        desc="This API token does not carry the permission this endpoint needs.",
        err_code="SCOPE-403",
    )

    def __init__(self, required: str) -> None:
        super().__init__(desc=f"This API token is missing the {required} scope.")


class UnscopableEndpointError(TokenScopeError):
    api_error = ApiError(
        code=403,
        msg="Not reachable with an API token",
        desc="This endpoint can only be used from a signed-in browser session.",
        err_code="SCOPE-403-SESSION",
    )


class UngrantableScopeError(TokenScopeError):
    api_error = ApiError(
        code=422,
        msg="Scope not grantable",
        desc="One or more requested scopes are not available to this account.",
        err_code="SCOPE-422",
    )

    def __init__(self, scopes: list[str]) -> None:
        if not scopes:
            super().__init__(desc="Grant at least one scope.")
            return
        super().__init__(desc=f"Scopes not grantable: {', '.join(scopes)}.")


class TeamError(ApiException, abstract=True):
    """Base for team membership and management errors."""


class NoTeamError(TeamError):
    api_error = ApiError(
        code=403,
        msg="Team required",
        desc="You must be in a team to submit answers or unlock hints.",
        err_code="SUB-403-TEAM",
    )


class TeamDisqualifiedError(TeamError):
    api_error = ApiError(
        code=403,
        msg="Team disqualified",
        desc="Your team has been disqualified and can no longer play.",
        err_code="SUB-403-DISQUALIFIED",
    )


class TeamCreationDisabledError(TeamError):
    api_error = ApiError(
        code=403,
        msg="Team creation disabled",
        desc="Creating a team is currently disabled.",
        err_code="TEAM-403-DISABLED",
    )


class TeamChangesDisabledError(TeamError):
    api_error = ApiError(
        code=403,
        msg="Team changes disabled",
        desc="Joining, creating or leaving a team is currently disabled.",
        err_code="TEAM-403-CHANGES-DISABLED",
    )


class AlreadyInTeamError(TeamError):
    api_error = ApiError(
        code=409,
        msg="Already in a team",
        desc="You are already a member of a team.",
        err_code="TEAM-409-MEMBER",
    )


class NotInTeamError(TeamError):
    api_error = ApiError(
        code=409,
        msg="Not in a team",
        desc="You are not currently in a team.",
        err_code="TEAM-409-NOT-MEMBER",
    )


class TeamPlayedError(TeamError):
    api_error = ApiError(
        code=409,
        msg="Team has played",
        desc=(
            "You cannot leave a team once it has submitted an answer, unlocked a "
            "hint, had its score adjusted or been disqualified."
        ),
        err_code="TEAM-409-PLAYED",
    )


class TeamFullError(TeamError):
    api_error = ApiError(
        code=409,
        msg="Team is full",
        desc="This team has reached its maximum member count.",
        err_code="TEAM-409-FULL",
    )


class TeamNotJoinableError(TeamError):
    api_error = ApiError(
        code=403,
        msg="Team disqualified",
        desc="This team has been disqualified and accepts no new member.",
        err_code="TEAM-403-DISQUALIFIED",
    )


class InvalidInviteCodeError(TeamError):
    api_error = ApiError(
        code=404,
        msg="Invalid invite code",
        desc="No team found with this invite code.",
        err_code="TEAM-404-CODE",
    )


class ProfileError(ApiException, abstract=True):
    """Base for self-service profile editing errors."""


class CustomizationDisabledError(ProfileError):
    api_error = ApiError(
        code=403,
        msg="Customization disabled",
        desc="Editing this profile is currently disabled.",
        err_code="PROFILE-403-DISABLED",
    )


class UnknownCustomFieldError(ProfileError):
    api_error = ApiError(
        code=422,
        msg="Unknown custom field",
        desc="A custom field does not exist or does not apply to this profile.",
        err_code="PROFILE-422-FIELD",
    )


class ProfileIncompleteError(ProfileError):
    api_error = ApiError(
        code=403,
        msg="Profile incomplete",
        desc="Fill in the required profile and team fields before playing.",
        err_code="SUB-403-PROFILE",
    )


class RequiredCustomFieldError(ProfileError):
    api_error = ApiError(
        code=422,
        msg="Required custom field missing",
        desc="A required custom field has no value.",
        err_code="PROFILE-422-REQUIRED",
    )


class InvalidCustomFieldValueError(ProfileError):
    api_error = ApiError(
        code=422,
        msg="Invalid custom field value",
        desc="A custom field value does not match its declared type.",
        err_code="PROFILE-422-VALUE",
    )


class CaptchaError(ApiException, abstract=True):
    """Base for captcha verification errors."""


class CaptchaRequiredError(CaptchaError):
    api_error = ApiError(
        code=400,
        msg="Captcha required",
        desc="Please complete the captcha challenge.",
        err_code="AUTH-CAPTCHA-REQUIRED",
    )


class CaptchaInvalidError(CaptchaError):
    api_error = ApiError(
        code=400,
        msg="Captcha verification failed",
        desc="The captcha token is invalid or has expired. Please try again.",
        err_code="AUTH-CAPTCHA-INVALID",
    )


class EmailError(ApiException, abstract=True):
    """Base for SMTP / email delivery errors."""


class EmailDisabledError(EmailError):
    api_error = ApiError(
        code=409,
        msg="Email disabled",
        desc="Email sending is not enabled. Enable it in the settings first.",
        err_code="EMAIL-409-DISABLED",
    )


class EmailMisconfiguredError(EmailError):
    api_error = ApiError(
        code=500,
        msg="Email misconfigured",
        desc="The SMTP service is not properly configured. Contact an administrator.",
        err_code="EMAIL-500",
    )


class EmailSendError(EmailError):
    api_error = ApiError(
        code=502,
        msg="Email delivery failed",
        desc="The SMTP server rejected or failed to deliver the message.",
        err_code="EMAIL-502",
    )


class OAuthError(ApiException, abstract=True):
    """Base for OAuth provider and account linking errors."""


class OAuthAccountAlreadyLinkedError(OAuthError):
    api_error = ApiError(
        code=409,
        msg="OAuth account already linked",
        desc="This provider account is already linked to a different user.",
        err_code="OAUTH-409-ALREADY-LINKED",
    )


class OAuthLinkNotStartedError(OAuthError):
    api_error = ApiError(
        code=409,
        msg="OAuth account not linked",
        desc="Link this provider from your account settings before signing in with it.",
        err_code="OAUTH-409-LINK-NOT-STARTED",
    )


class CannotUnlinkLastOAuthError(OAuthError):
    api_error = ApiError(
        code=409,
        msg="Cannot unlink last OAuth account",
        desc="You have no password set — keep at least one linked provider to retain login access.",
        err_code="OAUTH-409-LAST",
    )


class OAuthProviderConfigError(OAuthError):
    api_error = ApiError(
        code=500,
        msg="OAuth provider misconfigured",
        desc="The provider advertises no userinfo or JWKS URL.",
        err_code="OAUTH-500",
    )


class OAuthProviderResponseError(OAuthError):
    api_error = ApiError(
        code=502,
        msg="OAuth provider error",
        desc="The provider returned an invalid response.",
        err_code="OAUTH-502",
    )


class OAuth2ProtocolError(HTTPException):
    """An OAuth2 error rendered as ``{"error", "error_description"}``.

    RFC 6749 §5.2 / RFC 6750 §3, emitted by the handler ``main.py`` registers.
    """

    def __init__(
        self,
        status_code: int,
        error: str,
        description: str,
        *,
        headers: dict[str, str] | None = None,
    ) -> None:
        self.error = error
        self.error_description = description
        super().__init__(status_code, error, headers=headers)

    @classmethod
    def bearer(
        cls, status_code: int, error: str, description: str
    ) -> OAuth2ProtocolError:
        """Build the same error with an RFC 6750 §3 ``WWW-Authenticate`` challenge."""
        challenge = f'Bearer error="{error}", error_description="{description}"'
        return cls(
            status_code, error, description, headers={"WWW-Authenticate": challenge}
        )


class OAuth2ConsentError(ApiException, abstract=True):
    """Base for the consent-page endpoints of the OAuth2 authorization server."""


class OAuth2UnknownClientError(OAuth2ConsentError):
    api_error = ApiError(
        code=400,
        msg="Unknown OAuth2 client",
        desc="No enabled application is registered with this client_id.",
        err_code="OAUTH2-400-CLIENT",
    )


class OAuth2InvalidRequestError(OAuth2ConsentError):
    api_error = ApiError(
        code=400,
        msg="Invalid OAuth2 request",
        desc="The authorization request is malformed.",
        err_code="OAUTH2-400-REQUEST",
    )


class OAuth2AccessDeniedError(OAuth2ConsentError):
    api_error = ApiError(
        code=403,
        msg="Access denied",
        desc="Your role is not permitted to authorize this application.",
        err_code="OAUTH2-403-ROLE",
    )


class EventNotStartedError(ApiException):
    api_error = ApiError(
        code=403,
        msg="CTF not started",
        desc="The CTF has not started yet.",
        err_code="CTF-403-NOT-STARTED",
    )


class EventEndedError(ApiException):
    api_error = ApiError(
        code=403,
        msg="CTF ended",
        desc="The CTF has ended. Submissions are no longer accepted.",
        err_code="CTF-403-ENDED",
    )


class RateLimitedError(ApiException):
    api_error = ApiError(
        code=429,
        msg="Too many requests",
        desc="Too many attempts in a short time. Wait a moment and try again.",
        err_code="RATE-429",
    )


class AnswerCheckTimeoutError(ApiException):
    api_error = ApiError(
        code=503,
        msg="Answer check timed out",
        desc="Checking your answer took too long, so it was not counted. Try again.",
        err_code="SUB-503-TIMEOUT",
    )


class SequentialChallengeError(ApiException):
    api_error = ApiError(
        code=403,
        msg="Previous question not solved",
        desc="Complete the previous question first.",
        err_code="SUB-403-SEQ",
    )


class AttemptsExhaustedError(ApiException):
    """The team used every attempt the question allows."""

    api_error = ApiError(
        code=403,
        msg="No attempts left",
        desc="Your team has used every attempt allowed for this question.",
        err_code="SUB-403-ATTEMPTS",
    )


class HintAfterSolveError(ApiException):
    api_error = ApiError(
        code=409,
        msg="Question already solved",
        desc="Your team already solved this question, so its paid hints stay locked.",
        err_code="HINT-409-SOLVED",
    )


class FeedbackDisabledError(ApiException):
    api_error = ApiError(
        code=403,
        msg="Feedback disabled",
        desc="Challenge feedback is currently disabled.",
        err_code="FEEDBACK-403-DISABLED",
    )


class ChallengeNotCompletedError(ApiException):
    api_error = ApiError(
        code=403,
        msg="Challenge not completed",
        desc="Complete every question of this challenge before leaving feedback.",
        err_code="FEEDBACK-403-INCOMPLETE",
    )


class ConfigValidationError(ApiException):
    api_error = ApiError(
        code=422,
        msg="Configuration validation failed",
        desc="One or more configuration values are invalid.",
        err_code="CFG-422",
    )

    def __init__(self, errors: list[str]) -> None:
        super().__init__(desc="; ".join(errors))


class UploadTooLargeError(ApiException):
    api_error = ApiError(
        code=413,
        msg="Upload too large",
        desc="The uploaded file is larger than this server accepts.",
        err_code="FILE-413",
    )


class RequestTooLargeError(ApiException):
    api_error = ApiError(
        code=413,
        msg="Request too large",
        desc="The request body is larger than this endpoint accepts.",
        err_code="REQ-413",
    )


class NulCharacterError(ApiException):
    api_error = ApiError(
        code=422,
        msg="Invalid character",
        desc="The request contains a NUL character, which is not accepted.",
        err_code="REQ-422-NUL",
    )


class NothingToUpdateError(ApiException):
    api_error = ApiError(
        code=422,
        msg="Nothing to update",
        desc="Provide at least one field to update.",
        err_code="FILE-422",
    )


class FileNotFoundApiError(ApiException):
    api_error = ApiError(
        code=404,
        msg="File not found",
        desc="No file exists with the given identifier.",
        err_code="FILE-404",
    )


class SolutionBusyError(ApiException):
    api_error = ApiError(
        code=409,
        msg="Solution busy",
        desc="Another edit of this solution is in progress; reload and try again.",
        err_code="SOLUTION-409-BUSY",
    )


class FileInUseError(ApiException):
    api_error = ApiError(
        code=409,
        msg="File in use",
        desc="The file is still linked or referenced; unlink it or force the delete.",
        err_code="FILE-409-IN-USE",
    )


class InternalServerError(ApiException):
    api_error = ApiError(
        code=500,
        msg="Internal server error",
        desc="An unexpected error occurred.",
        err_code="INTERNAL-500",
    )


class BackupFailedError(ApiException):
    api_error = ApiError(
        code=400,
        msg="Backup operation failed",
        desc="The database backup or restore could not be carried out.",
        err_code="BACKUP-400",
    )


class BundleFailedError(ApiException):
    api_error = ApiError(
        code=400,
        msg="Bundle operation failed",
        desc="The content bundle could not be exported, planned or imported.",
        err_code="BUNDLE-400",
    )


class UnknownExportColumnError(ApiException):
    api_error = ApiError(
        code=422,
        msg="Unknown export column",
        desc="A requested scoreboard export column does not exist.",
        err_code="SCOREBOARD-422-COLUMN",
    )
