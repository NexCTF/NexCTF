from sqlalchemy.orm import joinedload, selectinload

from nexctf.model import (
    Challenge,
    ChallengeFeedback,
    CustomFieldDefinition,
    CustomFieldValue,
    CustomPage,
    Event,
    File,
    Hint,
    Link,
    Notification,
    OAuthAccount,
    OAuthProvider,
    OAuthServerClient,
    Question,
    SchedulerJob,
    SchedulerTask,
    ScoreAdjustment,
    Solution,
    Submission,
    Team,
    User,
    UserAgentSighting,
    UserSession,
    UserToken,
)
from nexctf.module.audit import AuditedCrud
from nexctf.util.crud import Crud


class TeamCrud(Crud[Team]):
    model = Team
    cursor_column = Team.created_at
    searchable_fields = [Team.name]
    facet_fields = [Team.bracket, Team.country, Team.is_disqualified]
    order_fields = [
        Team.name,
        Team.country,
        Team.bracket,
        Team.created_at,
    ]
    default_load_options = [
        selectinload(Team.users),
        selectinload(Team.submissions),
        selectinload(Team.score_adjustments),
    ]


class CustomFieldDefinitionCrud(AuditedCrud[CustomFieldDefinition]):
    model = CustomFieldDefinition
    cursor_column = CustomFieldDefinition.created_at
    searchable_fields = [CustomFieldDefinition.name, CustomFieldDefinition.label]
    facet_fields = [
        CustomFieldDefinition.target,
        CustomFieldDefinition.field_type,
        CustomFieldDefinition.is_public,
        CustomFieldDefinition.is_self_editable,
        CustomFieldDefinition.show_in_scoreboard,
        CustomFieldDefinition.is_required,
    ]
    order_fields = [
        CustomFieldDefinition.name,
        CustomFieldDefinition.target,
        CustomFieldDefinition.label,
        CustomFieldDefinition.field_type,
        CustomFieldDefinition.is_public,
        CustomFieldDefinition.is_self_editable,
        CustomFieldDefinition.show_in_scoreboard,
        CustomFieldDefinition.is_required,
        CustomFieldDefinition.created_at,
    ]
    default_load_options = []


class CustomFieldValueCrud(Crud[CustomFieldValue]):
    model = CustomFieldValue
    cursor_column = CustomFieldValue.created_at
    searchable_fields = []
    facet_fields = []
    order_fields = []
    default_load_options = [joinedload(CustomFieldValue.definition)]


class UserCrud(Crud[User]):
    model = User
    cursor_column = User.created_at
    searchable_fields = [User.username, User.email, User.role, (User.team, Team.name)]
    facet_fields = [User.is_active, User.role, (User.team, Team.name)]
    order_fields = [
        User.username,
        User.email,
        User.role,
        User.is_active,
        (User.team, Team.name),
        User.created_at,
    ]
    default_load_options = [joinedload(User.team)]


class UserTokenCrud(Crud[UserToken]):
    model = UserToken
    cursor_column = UserToken.created_at
    searchable_fields = [UserToken.name]
    facet_fields = []
    order_fields = [
        UserToken.name,
        (UserToken.user, User.username),
        UserToken.created_at,
    ]
    default_load_options = [joinedload(UserToken.user)]


class UserSessionCrud(Crud[UserSession]):
    model = UserSession
    cursor_column = UserSession.created_at
    searchable_fields = []
    facet_fields = []
    order_fields = [
        UserSession.last_seen_at,
        UserSession.created_at,
    ]
    default_load_options = []


class UserAgentSightingCrud(Crud[UserAgentSighting]):
    model = UserAgentSighting
    cursor_column = UserAgentSighting.last_seen_at
    searchable_fields = [
        UserAgentSighting.user_agent,
        (UserAgentSighting.user, User.username),
        (UserAgentSighting.team, Team.name),
    ]
    facet_fields = [UserAgentSighting.source, (UserAgentSighting.team, Team.name)]
    order_fields = [
        UserAgentSighting.last_seen_at,
        UserAgentSighting.first_seen_at,
        UserAgentSighting.user_agent,
        UserAgentSighting.source,
        (UserAgentSighting.user, User.username),
        (UserAgentSighting.team, Team.name),
        UserAgentSighting.created_at,
    ]
    default_load_options = [
        joinedload(UserAgentSighting.user),
        joinedload(UserAgentSighting.team),
    ]


class OAuthProviderCrud(AuditedCrud[OAuthProvider]):
    model = OAuthProvider
    cursor_column = OAuthProvider.created_at
    searchable_fields = [
        OAuthProvider.name,
        OAuthProvider.slug,
        OAuthProvider.discovery_url,
    ]
    facet_fields = [OAuthProvider.is_active]
    order_fields = [
        OAuthProvider.name,
        OAuthProvider.is_active,
        OAuthProvider.discovery_url,
        OAuthProvider.created_at,
    ]
    default_load_options = []


class OAuthAccountCrud(Crud[OAuthAccount]):
    model = OAuthAccount
    cursor_column = OAuthAccount.created_at
    searchable_fields = [
        OAuthAccount.subject,
        (OAuthAccount.user, User.username),
        (OAuthAccount.user, User.email),
    ]
    facet_fields = []
    order_fields = [
        OAuthAccount.subject,
        (OAuthAccount.user, User.username),
        (OAuthAccount.provider, OAuthProvider.name),
        OAuthAccount.created_at,
    ]
    default_load_options = [
        joinedload(OAuthAccount.user),
        joinedload(OAuthAccount.provider),
    ]


class ChallengeCrud(AuditedCrud[Challenge]):
    model = Challenge
    cursor_column = Challenge.created_at
    searchable_fields = [
        Challenge.title,
        Challenge.challenge_type,
        Challenge.category,
    ]
    facet_fields = [
        Challenge.challenge_type,
        Challenge.is_active,
        Challenge.sequential,
        Challenge.category,
        Challenge.tags,
    ]
    order_fields = [
        Challenge.title,
        Challenge.challenge_type,
        Challenge.is_active,
        Challenge.category,
        Challenge.created_at,
    ]
    default_load_options = [selectinload(Challenge.questions)]


class QuestionCrud(AuditedCrud[Question]):
    model = Question
    cursor_column = Question.created_at
    searchable_fields = [Question.label]
    facet_fields = [Question.challenge_id, Question.tags]
    order_fields = [
        Question.index,
        Question.points,
        Question.label,
        (Question.challenge, Challenge.title),
        Question.created_at,
    ]
    default_load_options = [
        selectinload(Question.hints),
        selectinload(Question.solutions),
        selectinload(Question.files),
        joinedload(Question.challenge),
    ]
    m2m_fields = {"files_ids": Question.files}


class HintCrud(AuditedCrud[Hint]):
    model = Hint
    cursor_column = Hint.created_at
    searchable_fields = [Hint.title]
    facet_fields = [Hint.question_id]
    order_fields = [
        Hint.order,
        Hint.cost,
        Hint.title,
        (Hint.question, Question.label),
        Hint.created_at,
    ]
    default_load_options = [selectinload(Hint.question)]


class LinkCrud(AuditedCrud[Link]):
    model = Link
    cursor_column = Link.created_at
    searchable_fields = [Link.name, Link.url]
    facet_fields = [Link.visibility, Link.is_enabled]
    order_fields = [
        Link.name,
        Link.url,
        Link.visibility,
        Link.is_enabled,
        Link.created_at,
    ]
    default_load_options = []


class SolutionCrud(Crud[Solution]):
    model = Solution
    cursor_column = Solution.created_at
    searchable_fields = [Solution.solve_type]
    facet_fields = [Solution.solve_type, Solution.question_id]
    order_fields = [
        Solution.solve_type,
        (Solution.question, Question.label),
        Solution.created_at,
    ]
    default_load_options = [joinedload(Solution.question)]


class NotificationCrud(AuditedCrud[Notification]):
    model = Notification
    cursor_column = Notification.created_at
    searchable_fields = [Notification.title, Notification.content]
    facet_fields = [
        Notification.is_broadcast,
        (Notification.created_by, User.username),
    ]
    order_fields = [
        Notification.title,
        Notification.is_broadcast,
        (Notification.created_by, User.username),
        Notification.created_at,
    ]
    default_load_options = [
        selectinload(Notification.teams),
        joinedload(Notification.created_by),
    ]
    m2m_fields = {"team_ids": Notification.teams}


class SubmissionCrud(Crud[Submission]):
    model = Submission
    cursor_column = Submission.created_at
    searchable_fields = [
        (Submission.question, Question.label),
    ]
    facet_fields = [
        Submission.is_correct,
        Submission.is_trap,
        (Submission.team, Team.name),
        (Submission.question, Question.challenge, Challenge.title),
        (Submission.question, Question.label),
    ]
    order_fields = [
        Submission.is_correct,
        Submission.is_trap,
        Submission.points_earned,
        (Submission.team, Team.name),
        (Submission.question, Question.label),
        (Submission.question, Question.challenge, Challenge.title),
        Submission.created_at,
    ]
    default_load_options = [
        joinedload(Submission.team),
        joinedload(Submission.question).joinedload(Question.challenge),
    ]


class ChallengeFeedbackCrud(Crud[ChallengeFeedback]):
    model = ChallengeFeedback
    cursor_column = ChallengeFeedback.created_at
    searchable_fields = [
        ChallengeFeedback.comment,
        (ChallengeFeedback.team, Team.name),
        (ChallengeFeedback.challenge, Challenge.title),
    ]
    facet_fields = [
        ChallengeFeedback.rating,
        (ChallengeFeedback.team, Team.name),
        (ChallengeFeedback.challenge, Challenge.title),
    ]
    order_fields = [
        ChallengeFeedback.rating,
        (ChallengeFeedback.team, Team.name),
        (ChallengeFeedback.challenge, Challenge.title),
        ChallengeFeedback.created_at,
    ]
    default_load_options = [
        joinedload(ChallengeFeedback.team),
        joinedload(ChallengeFeedback.challenge),
    ]


class FileCrud(Crud[File]):
    model = File
    cursor_column = File.created_at
    searchable_fields = [File.name, File.original_filename, File.mime_type]
    facet_fields = [File.mime_type, File.is_public]
    order_fields = [
        File.name,
        File.original_filename,
        File.file_size,
        File.mime_type,
        File.is_public,
        File.created_at,
    ]
    default_load_options = []


class ScoreAdjustmentCrud(Crud[ScoreAdjustment]):
    model = ScoreAdjustment
    cursor_column = ScoreAdjustment.created_at
    searchable_fields = [ScoreAdjustment.reason, (ScoreAdjustment.team, Team.name)]
    facet_fields = [
        (ScoreAdjustment.team, Team.name),
        (ScoreAdjustment.challenge, Challenge.title),
        (ScoreAdjustment.created_by, User.username),
    ]
    order_fields = [
        ScoreAdjustment.amount,
        (ScoreAdjustment.team, Team.name),
        (ScoreAdjustment.challenge, Challenge.title),
        (ScoreAdjustment.created_by, User.username),
        ScoreAdjustment.created_at,
    ]
    default_load_options = [
        joinedload(ScoreAdjustment.team),
        joinedload(ScoreAdjustment.challenge),
        joinedload(ScoreAdjustment.created_by),
    ]


class OAuthServerClientCrud(AuditedCrud[OAuthServerClient]):
    model = OAuthServerClient
    cursor_column = OAuthServerClient.created_at
    searchable_fields = [OAuthServerClient.name, OAuthServerClient.client_id]
    facet_fields = [OAuthServerClient.is_active]
    order_fields = [
        OAuthServerClient.name,
        OAuthServerClient.is_active,
        OAuthServerClient.client_id,
        OAuthServerClient.created_at,
    ]
    default_load_options = []


class SchedulerJobCrud(Crud[SchedulerJob]):
    model = SchedulerJob
    cursor_column = SchedulerJob.created_at
    searchable_fields = [SchedulerJob.name, SchedulerJob.job_type]
    facet_fields = [SchedulerJob.job_type, SchedulerJob.is_active]
    order_fields = [
        SchedulerJob.name,
        SchedulerJob.job_type,
        SchedulerJob.scheduled_at,
        SchedulerJob.is_active,
        SchedulerJob.created_at,
    ]
    default_load_options = []


class SchedulerTaskCrud(Crud[SchedulerTask]):
    model = SchedulerTask
    cursor_column = SchedulerTask.created_at
    searchable_fields = [SchedulerTask.status]
    facet_fields = [SchedulerTask.status]
    order_fields = [
        SchedulerTask.started_at,
        SchedulerTask.status,
        SchedulerTask.completed_at,
        SchedulerTask.created_at,
    ]
    default_load_options = []


class PageCrud(AuditedCrud[CustomPage]):
    model = CustomPage
    cursor_column = CustomPage.created_at
    searchable_fields = [CustomPage.title, CustomPage.slug]
    facet_fields = [CustomPage.is_published, CustomPage.nav_placement]
    order_fields = [
        CustomPage.title,
        CustomPage.slug,
        CustomPage.is_published,
        CustomPage.nav_placement,
        CustomPage.created_at,
    ]
    default_load_options = []


class EventCrud(Crud[Event]):
    model = Event
    cursor_column = Event.created_at
    searchable_fields = [
        Event.event_type,
        Event.target_type,
        Event.target_label,
        (Event.actor, User.username),
    ]
    facet_fields = [
        Event.event_type,
        Event.target_type,
        (Event.actor, User.username),
    ]
    order_fields = [
        Event.event_type,
        Event.target_type,
        (Event.actor, User.username),
        Event.created_at,
    ]
    default_load_options = [
        joinedload(Event.actor),
    ]
