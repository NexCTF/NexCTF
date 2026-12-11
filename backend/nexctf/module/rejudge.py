"""Re-judge a question's submissions in a background job.

Edits only bump ``Question.rejudge_requested`` and queue the job. The job runs
the solutions' ``verify`` (possibly sandboxed and slow) with no transaction
open, then writes the new scores in one short transaction under the question
lock, so player submits and other edits are never held behind a sandbox.
"""

from __future__ import annotations

import json
import logging
import time
from collections.abc import Sequence
from datetime import timedelta
from uuid import UUID

from fastapi_toolsets.exceptions import LockTimeoutError, NotFoundError
from pydantic import BaseModel
from redis.asyncio import Redis
from sqlalchemy import and_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from nexctf.core.cache import get_client as get_redis_client
from nexctf.core.cache import try_lock
from nexctf.core.db import get_db_context
from nexctf.exceptions import SolutionTimeoutError
from nexctf.model import Question, Submission
from nexctf.module.audit import audit_actor
from nexctf.module.events import emit
from nexctf.module.submission import (
    Verdict,
    answer_key,
    apply_verdicts,
    emit_rescored,
    invalidate_scores,
    load_question,
    lock_question,
    question_submissions,
    verify_answer,
)
from nexctf.plugins.declare import CronDef, Plugin, TaskDef
from nexctf.tasks.queue import enqueue

logger = logging.getLogger(__name__)

JOB_TIMEOUT = 3600.0
# Outlives the job's own timeout, so a crashed worker frees the question.
_LOCK_TTL = timedelta(seconds=JOB_TIMEOUT + 120)
_PROGRESS_SECONDS = 1.0
# How long the write waits for in-flight submits before retrying the pass.
_LOCK_WAIT = "5s"
# A re-judge is owed and its last attempt did not fail.
_PENDING = and_(
    Question.rejudge_requested > Question.rejudge_completed,
    Question.rejudge_failed.is_(False),
)


class RejudgePayload(BaseModel):
    """Which question to re-judge, and who asked, for the audit event."""

    question_id: UUID
    actor_id: UUID | None = None
    ip: str | None = None


class RejudgeStatus(BaseModel):
    """Whether a re-judge is pending, and how far the running one got."""

    pending: bool
    failed: bool = False
    done: int | None = None
    total: int | None = None


def _lock_key(question_id: UUID) -> str:
    return f"rejudge:lock:{question_id}"


def _progress_key(question_id: UUID) -> str:
    return f"rejudge:progress:{question_id}"


async def request_rejudge(session: AsyncSession, question_id: UUID) -> None:
    """Mark *question_id* for re-judging and queue the job in this transaction.

    Raises:
        NotFoundError: If the question does not exist.
    """
    actor_id, ip = audit_actor()
    bumped = await session.scalar(
        update(Question)
        .where(Question.id == question_id)
        .values(rejudge_requested=Question.rejudge_requested + 1, rejudge_failed=False)
        .returning(Question.id)
    )
    if bumped is None:
        raise NotFoundError()
    await enqueue(
        session,
        REJUDGE_TASK,
        RejudgePayload(question_id=question_id, actor_id=actor_id, ip=ip),
    )


async def rejudge_status(
    session: AsyncSession, redis: Redis, question_id: UUID
) -> RejudgeStatus:
    """Report the re-judge state of *question_id*.

    Raises:
        NotFoundError: If the question does not exist.
    """
    row = (
        await session.execute(
            select(_PENDING, Question.rejudge_failed).where(Question.id == question_id)
        )
    ).one_or_none()
    if row is None:
        raise NotFoundError()
    pending, failed = row
    raw = await redis.get(_progress_key(question_id)) if pending else None
    if not raw:
        return RejudgeStatus(pending=pending, failed=failed)
    progress = json.loads(raw)
    return RejudgeStatus(pending=True, done=progress["done"], total=progress["total"])


class _Judge:
    """Verdicts for one question, gathered with no transaction open."""

    def __init__(self, redis: Redis, question_id: UUID) -> None:
        self.redis = redis
        self.question_id = question_id
        self.key: object = None
        self.verdicts: dict[UUID, Verdict] = {}
        self.timeouts: dict[UUID, tuple[SolutionTimeoutError, UUID]] = {}
        self._reported_at = 0.0

    def reset_if_changed(self, question: Question) -> None:
        """Forget every verdict when the question's flags or solutions changed."""
        key = answer_key(question)
        if key != self.key:
            self.key = key
            self.verdicts.clear()
            self.timeouts.clear()

    async def judge(self, question: Question, subs: Sequence[Submission]) -> None:
        """Verify the *subs* without a verdict yet, reporting progress."""
        todo = [s for s in subs if s.id not in self.verdicts]
        already = len(subs) - len(todo)
        for i, sub in enumerate(todo):
            await self._progress(already + i, len(subs))
            verdict, timeouts = await verify_answer(question, sub.answer, sub.team_id)
            self.verdicts[sub.id] = verdict
            for exc in timeouts:
                if exc.solution_id is not None:
                    self.timeouts.setdefault(exc.solution_id, (exc, sub.team_id))
        await self._progress(len(subs), len(subs), force=True)

    async def _progress(self, done: int, total: int, *, force: bool = False) -> None:
        """Publish progress at most every ``_PROGRESS_SECONDS``, unless *force*."""
        now = time.monotonic()
        if not force and now - self._reported_at < _PROGRESS_SECONDS:
            return
        self._reported_at = now
        await self.redis.set(
            _progress_key(self.question_id),
            json.dumps({"done": done, "total": total}),
            ex=_LOCK_TTL,
        )


async def _snapshot(
    session: AsyncSession, question_id: UUID
) -> tuple[Question, Sequence[Submission]] | None:
    """Load the question and its submissions, then end the read transaction."""
    question = await load_question(session, question_id)
    if question is None:
        await session.commit()
        return None
    subs = await question_submissions(session, question_id)
    await session.commit()
    return question, subs


async def _emit_timeout(
    session: AsyncSession,
    redis: Redis,
    question: Question,
    solution_id: UUID,
    team_id: UUID,
) -> None:
    """Audit a solution that timed out while re-judging *question*."""
    await emit(
        session,
        redis,
        event_type="solution.timeout",
        target_type="questions",
        target_id=question.id,
        target_label=question.label,
        meta={
            "solution_id": str(solution_id),
            "team_id": str(team_id),
            "context": "recalculation",
        },
    )


async def _write(
    session: AsyncSession, redis: Redis, judge: _Judge, payload: RejudgePayload
) -> bool:
    """Apply the verdicts under the question lock; False to retry the pass.

    Nothing is verified under the lock: it is given up, to verify outside it,
    when the flags or solutions changed or submissions arrived meanwhile, and
    when in-flight submits hold it past ``_LOCK_WAIT``.
    """
    try:
        await lock_question(session, payload.question_id, timeout=_LOCK_WAIT)
    except LockTimeoutError:
        await session.rollback()
        return False
    # Read first: an edit committing after this read stays pending.
    requested = await session.scalar(
        select(Question.rejudge_requested).where(Question.id == payload.question_id)
    )
    question = await load_question(session, payload.question_id)
    if question is None or requested is None:
        await session.commit()
        return True
    subs = await question_submissions(session, payload.question_id)
    if answer_key(question) != judge.key or any(
        s.id not in judge.verdicts for s in subs
    ):
        await session.commit()
        return False

    outcome = apply_verdicts(question, subs, judge.verdicts)
    for solution_id, (_, team_id) in judge.timeouts.items():
        await _emit_timeout(session, redis, question, solution_id, team_id)
    if outcome.affected:
        await emit_rescored(
            session, redis, question, outcome, actor_id=payload.actor_id, ip=payload.ip
        )
    await session.execute(
        update(Question)
        .where(Question.id == question.id)
        .values(rejudge_completed=requested)
    )
    await session.commit()
    await invalidate_scores(redis, outcome.affected)
    return True


async def _rejudge_once(
    session: AsyncSession, redis: Redis, payload: RejudgePayload
) -> None:
    """Re-judge every submission once, to the latest requested version.

    Each pass verifies only what the last one had not; under steady traffic
    that is the few submissions sent meanwhile, so the passes converge.
    """
    judge = _Judge(redis, payload.question_id)
    while True:
        snapshot = await _snapshot(session, payload.question_id)
        if snapshot is None:
            return
        question, subs = snapshot
        judge.reset_if_changed(question)
        await judge.judge(question, subs)
        if await _write(session, redis, judge, payload):
            return


async def _pending(session: AsyncSession, question_id: UUID) -> bool:
    pending = await session.scalar(select(_PENDING).where(Question.id == question_id))
    await session.commit()
    return bool(pending)


async def _mark_failed(session: AsyncSession, question_id: UUID) -> None:
    """Record the failure, so nothing retries it until the next request."""
    await session.rollback()
    await session.execute(
        update(Question).where(Question.id == question_id).values(rejudge_failed=True)
    )
    await session.commit()


async def rejudge_question(
    session: AsyncSession, redis: Redis, payload: RejudgePayload
) -> None:
    """Catch the question up to its latest requested re-judge.

    One job per question runs at a time: a job finding the question taken
    returns, and the holder checks again after letting go, so no edit is lost.
    A failure is recorded on the question, which waits for the next edit or an
    explicit re-judge instead of being retried forever.
    """
    question_id = payload.question_id
    while await _pending(session, question_id):
        async with try_lock(redis, _lock_key(question_id), _LOCK_TTL) as held:
            if not held:
                return
            try:
                await _rejudge_once(session, redis, payload)
            except Exception:
                logger.exception("rejudge of question %s failed", question_id)
                await _mark_failed(session, question_id)
                raise
            finally:
                await redis.delete(_progress_key(question_id))


async def requeue_pending(session: AsyncSession, redis: Redis) -> int:
    """Queue a job for each question left pending with no job holding it."""
    ids = (await session.scalars(select(Question.id).where(_PENDING))).all()
    queued = 0
    for question_id in ids:
        if not await redis.exists(_lock_key(question_id)):
            await enqueue(
                session,
                REJUDGE_TASK,
                RejudgePayload(question_id=question_id),
                dedupe_key=f"rejudge:{question_id}",
            )
            queued += 1
    await session.commit()
    return queued


async def _run_rejudge(payload: RejudgePayload) -> None:
    async with get_db_context() as session:
        await rejudge_question(session, get_redis_client(), payload)


async def _requeue_cron() -> None:
    async with get_db_context() as session:
        await requeue_pending(session, get_redis_client())


REJUDGE_TASK = TaskDef(
    "rejudge_question", _run_rejudge, RejudgePayload, timeout=JOB_TIMEOUT
)

plugin = Plugin(
    tasks=[REJUDGE_TASK],
    crons=[CronDef("rejudge_requeue", "*/5 * * * *", _requeue_cron)],
)
