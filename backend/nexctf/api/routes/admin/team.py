from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends
from fastapi_toolsets.exceptions import ConflictError, NotFoundError
from fastapi_toolsets.schemas import PaginatedResponse, Response
from pydantic import TypeAdapter
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from nexctf import crud
from nexctf.api.dep import ConfigDep, RedisDep, SessionDep
from nexctf.api.validation import validate_if_changed
from nexctf.model import (
    ChallengeFeedback,
    CustomFieldValue,
    ScoreAdjustment,
    Submission,
    Team,
)
from nexctf.module.audit import audit_actor
from nexctf.module.custom_field import replace_custom_field_values
from nexctf.module.events import emit
from nexctf.module.scoreboard.compute import compute_team_score
from nexctf.module.stats import compute_admin_team_challenge_stats
from nexctf.schema.custom_field import AdminCustomFieldValueRead
from nexctf.schema.feedback import AdminFeedbackRead
from nexctf.schema.score_adjustment import AdminScoreAdjustmentRead
from nexctf.schema.scoreboard import PublicTeamScoreDetail
from nexctf.schema.stats import AdminTeamChallengeStats
from nexctf.schema.submission import AdminSubmissionRead
from nexctf.schema.team import (
    AdminTeamCreate,
    AdminTeamCreateRequest,
    AdminTeamDetailRead,
    AdminTeamMember,
    AdminTeamRead,
    AdminTeamUpdate,
    AdminTeamUpdateRequest,
    TeamName,
)
from nexctf.util.datetime import parse_config_dt

team_router = APIRouter(prefix="/team", tags=["Team"])

_team_name_adapter: TypeAdapter[str] = TypeAdapter(TeamName)


@team_router.get("")
async def get_teams(
    session: SessionDep,
    params: Annotated[dict, Depends(crud.TeamCrud.paginate_params())],
) -> PaginatedResponse[AdminTeamRead]:
    return await crud.TeamCrud.paginate(
        session=session,
        **params,
        schema=AdminTeamRead,
    )


@team_router.post("")
async def create_team(
    session: SessionDep,
    obj: AdminTeamCreateRequest,
) -> Response[AdminTeamRead]:
    try:
        result = await crud.TeamCrud.create(
            session=session,
            obj=AdminTeamCreate(**obj.model_dump(exclude={"custom_fields"})),
            schema=AdminTeamRead,
        )
    except IntegrityError:
        raise ConflictError(detail="Team name already taken")
    if result.data is not None:
        await replace_custom_field_values(
            session, obj.custom_fields, team_id=result.data.id, self_service=False
        )
    return result


@team_router.get("/{uuid}/detail")
async def get_team_detail(
    session: SessionDep,
    uuid: UUID,
) -> Response[AdminTeamDetailRead]:
    team = await crud.TeamCrud.first(session=session, filters=[Team.id == uuid])
    if team is None:
        raise NotFoundError()
    cfv_rows = await crud.CustomFieldValueCrud.get_multi(
        session=session, filters=[CustomFieldValue.team_id == uuid]
    )
    return Response(
        data=AdminTeamDetailRead(
            id=team.id,
            name=team.name,
            country=team.country,
            bracket=team.bracket,
            links=team.links or [],
            is_disqualified=team.is_disqualified,
            invite_code=team.invite_code,
            created_at=team.created_at,
            updated_at=team.updated_at,
            users=[AdminTeamMember.model_validate(u) for u in team.users],
            custom_field_values=[
                AdminCustomFieldValueRead.model_validate(cfv) for cfv in cfv_rows
            ],
        )
    )


@team_router.get("/{uuid}/submissions")
async def get_team_submissions(
    session: SessionDep,
    uuid: UUID,
    params: Annotated[
        dict,
        Depends(
            crud.SubmissionCrud.paginate_params(
                facet_fields=crud.SubmissionCrud.facets_without(
                    (Submission.team, Team.name)
                )
            )
        ),
    ],
) -> PaginatedResponse[AdminSubmissionRead]:
    return await crud.SubmissionCrud.paginate(
        session=session,
        **params,
        filters=[Submission.team_id == uuid],
        schema=AdminSubmissionRead,
    )


@team_router.get("/{uuid}/feedback")
async def get_team_feedbacks(
    session: SessionDep,
    uuid: UUID,
    params: Annotated[
        dict,
        Depends(
            crud.ChallengeFeedbackCrud.paginate_params(
                facet_fields=crud.ChallengeFeedbackCrud.facets_without(
                    (ChallengeFeedback.team, Team.name)
                )
            )
        ),
    ],
) -> PaginatedResponse[AdminFeedbackRead]:
    return await crud.ChallengeFeedbackCrud.paginate(
        session=session,
        **params,
        filters=[ChallengeFeedback.team_id == uuid],
        schema=AdminFeedbackRead,
    )


@team_router.get("/{uuid}/score-adjustments")
async def get_team_score_adjustments(
    session: SessionDep,
    uuid: UUID,
    params: Annotated[
        dict,
        Depends(
            crud.ScoreAdjustmentCrud.paginate_params(
                facet_fields=crud.ScoreAdjustmentCrud.facets_without(
                    (ScoreAdjustment.team, Team.name)
                )
            )
        ),
    ],
) -> PaginatedResponse[AdminScoreAdjustmentRead]:
    return await crud.ScoreAdjustmentCrud.paginate(
        session=session,
        **params,
        filters=[ScoreAdjustment.team_id == uuid],
        schema=AdminScoreAdjustmentRead,
    )


@team_router.get("/{uuid}/score")
async def get_team_score_detail(
    session: SessionDep,
    uuid: UUID,
    overrides: ConfigDep,
) -> Response[PublicTeamScoreDetail]:
    """Score breakdown ignoring ``ctf.freeze_time``: admins see live numbers."""
    end_time = parse_config_dt("ctf.end_time", overrides)
    try:
        return Response(
            data=await compute_team_score(
                session, uuid, end_time=end_time, include_inactive=True
            )
        )
    except ValueError:
        raise NotFoundError()


@team_router.get("/{uuid}/challenge-stats")
async def get_team_challenge_stats(
    session: SessionDep,
    uuid: UUID,
) -> Response[list[AdminTeamChallengeStats]]:
    stats = await compute_admin_team_challenge_stats(session, uuid)
    return Response(data=stats)


@team_router.get("/{uuid}")
async def get_team(
    session: SessionDep,
    uuid: UUID,
) -> Response[AdminTeamRead]:
    return await crud.TeamCrud.get(
        session=session,
        filters=[Team.id == uuid],
        schema=AdminTeamRead,
    )


@team_router.put("/{uuid}")
async def update_team(
    session: SessionDep,
    redis: RedisDep,
    uuid: UUID,
    obj: AdminTeamUpdateRequest,
) -> Response[AdminTeamRead]:
    stored = (
        await session.execute(
            select(Team.is_disqualified, Team.name).where(Team.id == uuid)
        )
    ).one_or_none()
    if stored is None:
        raise NotFoundError()
    fields = obj.model_dump(exclude={"custom_fields"}, exclude_unset=True)
    validate_if_changed(fields, "name", stored.name, _team_name_adapter)
    try:
        result = await crud.TeamCrud.update(
            session=session,
            filters=[Team.id == uuid],
            obj=AdminTeamUpdate(**fields),
            schema=AdminTeamRead,
        )
    except IntegrityError:
        raise ConflictError(detail="Team name already taken")
    if obj.custom_fields is not None:
        await replace_custom_field_values(
            session, obj.custom_fields, team_id=uuid, self_service=False
        )
    if (
        result.data is not None
        and result.data.is_disqualified != stored.is_disqualified
    ):
        await _emit_disqualification(session, redis, result.data)
    return result


async def _emit_disqualification(
    session: SessionDep, redis: RedisDep, team: AdminTeamRead
) -> None:
    """Record that *team* was disqualified or reinstated."""
    actor_id, ip = audit_actor()
    await emit(
        session,
        redis,
        event_type=(
            "admin.team_disqualified"
            if team.is_disqualified
            else "admin.team_reinstated"
        ),
        actor_id=actor_id,
        target_type="teams",
        target_id=team.id,
        target_label=team.name,
        ip=ip,
    )


@team_router.delete("/{uuid}")
async def delete_team(session: SessionDep, uuid: UUID) -> Response[None]:
    return await crud.TeamCrud.delete(
        session=session, filters=[Team.id == uuid], return_response=True
    )
