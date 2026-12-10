"""Tests for re-judging a question's submissions in a background job."""

from __future__ import annotations

from typing import cast

import pytest
from fastapi_toolsets.exceptions import LockTimeoutError
from httpx import AsyncClient
from redis.asyncio import Redis
from sqlalchemy import Table, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from nexctf.api.routes.admin.solution import _lock_solution as lock_solution
from nexctf.model import Submission, Team, User
from nexctf.model.question import Question
from nexctf.module import rejudge
from nexctf.module.rejudge import request_rejudge, requeue_pending
from nexctf.plugins.builtin.challenge.standard.model import StandardChallenge
from nexctf.plugins.builtin.solution.match.model import MatchSolution

from ..base import run_rejudges

FLAG = "flag{rejudge}"
NEW_FLAG = "flag{rejudge-v2}"


async def _question(db_session: AsyncSession) -> tuple[Question, MatchSolution]:
    challenge = StandardChallenge(title="Rejudge", is_active=True)
    db_session.add(challenge)
    await db_session.flush()
    question = Question(label="Q", points=100, challenge_id=challenge.id)
    db_session.add(question)
    await db_session.flush()
    solution = MatchSolution(value=FLAG, question_id=question.id)
    db_session.add(solution)
    await db_session.flush()
    return question, solution


async def _submit(
    db_session: AsyncSession, question: Question, answer: str, name: str
) -> Team:
    """Record *answer* for a new team, scored as the submit endpoint would."""
    team = Team(name=name)
    db_session.add(team)
    await db_session.flush()
    correct = answer == FLAG
    db_session.add(
        Submission(
            answer=answer,
            is_correct=correct,
            correct_at_submit=correct,
            points_earned=100 if correct else 0,
            team_id=team.id,
            question_id=question.id,
        )
    )
    await db_session.flush()
    return team


async def _earned(db_session: AsyncSession, team: Team) -> int:
    rows = await db_session.scalars(
        select(Submission.points_earned)
        .where(Submission.team_id == team.id)
        .execution_options(populate_existing=True)
    )
    return sum(rows)


async def _versions(db_session: AsyncSession, question: Question) -> tuple[int, int]:
    row = (
        await db_session.execute(
            select(Question.rejudge_requested, Question.rejudge_completed).where(
                Question.id == question.id
            )
        )
    ).one()
    return row.rejudge_requested, row.rejudge_completed


async def _set_flag(admin: AsyncClient, solution: MatchSolution, query: str = ""):
    return await admin.put(
        f"/admin/solution/{solution.id}{query}",
        json={"id": str(solution.id), "value": NEW_FLAG},
    )


class TestSolutionEdit:
    async def test_the_edit_queues_the_rejudge_instead_of_running_it(
        self,
        admin_client: tuple[AsyncClient, User],
        db_session: AsyncSession,
        mock_redis,
    ) -> None:
        admin, _ = admin_client
        question, solution = await _question(db_session)
        old = await _submit(db_session, question, FLAG, "old")
        new = await _submit(db_session, question, NEW_FLAG, "new")

        resp = await _set_flag(admin, solution)

        assert resp.status_code == 200, resp.text
        assert await _earned(db_session, old) == 100
        assert await _versions(db_session, question) == (1, 0)
        status = (await admin.get(f"/admin/question/{question.id}/rejudge")).json()
        assert status["data"]["pending"] is True

        assert await run_rejudges(db_session, mock_redis) == 1

        assert await _earned(db_session, old) == 0
        assert await _earned(db_session, new) == 100
        assert await _versions(db_session, question) == (1, 1)
        status = (await admin.get(f"/admin/question/{question.id}/rejudge")).json()
        assert status["data"]["pending"] is False

    async def test_saving_without_rejudging_queues_nothing(
        self,
        admin_client: tuple[AsyncClient, User],
        db_session: AsyncSession,
        mock_redis,
    ) -> None:
        admin, _ = admin_client
        question, solution = await _question(db_session)
        old = await _submit(db_session, question, FLAG, "old")

        resp = await _set_flag(admin, solution, "?rejudge=false")

        assert resp.status_code == 200, resp.text
        assert await run_rejudges(db_session, mock_redis) == 0
        assert await _versions(db_session, question) == (0, 0)
        assert await _earned(db_session, old) == 100

    async def test_rejudge_now_catches_up_a_skipped_rejudge(
        self,
        admin_client: tuple[AsyncClient, User],
        db_session: AsyncSession,
        mock_redis,
    ) -> None:
        admin, _ = admin_client
        question, solution = await _question(db_session)
        old = await _submit(db_session, question, FLAG, "old")
        await _set_flag(admin, solution, "?rejudge=false")

        resp = await admin.post(f"/admin/question/{question.id}/rejudge")
        await run_rejudges(db_session, mock_redis)

        assert resp.status_code == 202, resp.text
        assert resp.json()["data"]["pending"] is True
        assert await _earned(db_session, old) == 0

    async def test_rejudge_of_an_unknown_question_is_404(
        self, admin_client: tuple[AsyncClient, User]
    ) -> None:
        admin, _ = admin_client
        missing = "00000000-0000-4000-8000-000000000000"

        assert (
            await admin.get(f"/admin/question/{missing}/rejudge")
        ).status_code == 404
        assert (
            await admin.post(f"/admin/question/{missing}/rejudge")
        ).status_code == 404


class TestConcurrentEdit:
    async def test_an_edit_while_another_holds_the_solution_is_refused(
        self,
        admin_client: tuple[AsyncClient, User],
        db_session: AsyncSession,
        sessions: async_sessionmaker,
    ) -> None:
        admin, _ = admin_client
        question, solution = await _question(db_session)
        await db_session.commit()
        async with sessions() as other, other.begin():
            await lock_solution(other, solution.id)
            put = await _set_flag(admin, solution)
            delete = await admin.delete(f"/admin/solution/{solution.id}")

        for resp in (put, delete):
            assert resp.status_code == 409, resp.text
            assert resp.json()["error_code"] == "SOLUTION-409-BUSY"
        assert await _versions(db_session, question) == (0, 0)


async def _request(session: AsyncSession, question: Question) -> None:
    """Request a re-judge and commit, as an edit would."""
    await request_rejudge(session, question.id)
    await session.commit()


class TestJob:
    async def test_answers_are_verified_with_no_transaction_open(
        self, db_session: AsyncSession, mock_redis, monkeypatch
    ) -> None:
        question, _ = await _question(db_session)
        await _submit(db_session, question, "nope", "a")
        await _submit(db_session, question, FLAG, "b")
        await _request(db_session, question)
        open_tx: list[bool] = []
        verify = MatchSolution.verify

        async def _spy(self: MatchSolution, answer: str, **kw: object) -> bool:
            open_tx.append(db_session.in_transaction())
            return await verify(self, answer, **kw)

        monkeypatch.setattr(MatchSolution, "verify", _spy)
        await run_rejudges(db_session, mock_redis)

        assert open_tx == [False, False]
        assert await _versions(db_session, question) == (1, 1)

    async def test_a_flag_changed_during_verification_is_judged_again(
        self, db_session: AsyncSession, mock_redis, monkeypatch
    ) -> None:
        """An edit landing mid-job is caught up before the job ends."""
        question, solution = await _question(db_session)
        team = await _submit(db_session, question, NEW_FLAG, "team")
        await _request(db_session, question)
        match = cast(Table, MatchSolution.__table__)
        verify = MatchSolution.verify
        edited: list[bool] = []

        async def _edit_once(self: MatchSolution, answer: str, **kw: object) -> bool:
            if not edited:
                edited.append(True)
                await db_session.execute(
                    update(match)
                    .where(match.c.id == solution.id)
                    .values(value=NEW_FLAG)
                )
                await _request(db_session, question)
            return await verify(self, answer, **kw)

        monkeypatch.setattr(MatchSolution, "verify", _edit_once)
        await run_rejudges(db_session, mock_redis)

        assert await _earned(db_session, team) == 100
        assert await _versions(db_session, question) == (2, 2)

    async def test_a_submission_arriving_during_verification_is_scored(
        self, db_session: AsyncSession, mock_redis, monkeypatch
    ) -> None:
        question, _ = await _question(db_session)
        await _submit(db_session, question, "nope", "early")
        await _request(db_session, question)
        late = Team(name="late")
        db_session.add(late)
        await db_session.commit()
        verify = MatchSolution.verify

        async def _late_submit(self: MatchSolution, answer: str, **kw: object) -> bool:
            if answer == "nope":
                db_session.add(
                    Submission(answer=FLAG, team_id=late.id, question_id=question.id)
                )
                await db_session.commit()
            return await verify(self, answer, **kw)

        monkeypatch.setattr(MatchSolution, "verify", _late_submit)
        await run_rejudges(db_session, mock_redis)

        assert await _earned(db_session, late) == 100

    async def test_nothing_pending_runs_nothing(
        self, db_session: AsyncSession, mock_redis, monkeypatch
    ) -> None:
        question, _ = await _question(db_session)
        await _submit(db_session, question, FLAG, "team")
        await db_session.commit()

        async def _fail(*_a: object, **_kw: object) -> bool:
            raise AssertionError("verified with nothing pending")

        monkeypatch.setattr(MatchSolution, "verify", _fail)
        await run_rejudges(db_session, mock_redis)


class TestQuestionLock:
    async def test_a_question_held_by_another_job_is_left_to_it(
        self, db_session: AsyncSession, redis: Redis
    ) -> None:
        question, _ = await _question(db_session)
        await _request(db_session, question)
        key = rejudge._lock_key(question.id)
        await redis.set(key, "other-job", ex=60)
        try:
            await run_rejudges(db_session, redis)
            assert await _versions(db_session, question) == (1, 0)
            assert await requeue_pending(db_session, redis) == 0
        finally:
            await redis.delete(key)

        assert await requeue_pending(db_session, redis) == 1
        assert await run_rejudges(db_session, redis) == 1
        assert await _versions(db_session, question) == (1, 1)
        assert not await redis.exists(key, rejudge._progress_key(question.id))

    async def test_progress_is_reported_while_running(
        self,
        admin_client: tuple[AsyncClient, User],
        db_session: AsyncSession,
        redis: Redis,
        monkeypatch,
    ) -> None:
        admin, _ = admin_client
        question, _ = await _question(db_session)
        for i in range(3):
            await _submit(db_session, question, f"try {i}", f"team {i}")
        await _request(db_session, question)
        seen: list[dict[str, object]] = []
        verify = MatchSolution.verify

        async def _watch(self: MatchSolution, answer: str, **kw: object) -> bool:
            status = await rejudge.rejudge_status(db_session, redis, question.id)
            seen.append(status.model_dump())
            return await verify(self, answer, **kw)

        monkeypatch.setattr(MatchSolution, "verify", _watch)
        await run_rejudges(db_session, redis)

        assert seen[0] == {"pending": True, "failed": False, "done": 0, "total": 3}
        final = (await admin.get(f"/admin/question/{question.id}/rejudge")).json()
        assert final["data"] == {
            "pending": False,
            "failed": False,
            "done": None,
            "total": None,
        }


class TestJobRaces:
    async def test_an_edit_landing_while_the_job_writes_stays_pending(
        self,
        db_session: AsyncSession,
        sessions: async_sessionmaker,
        mock_redis,
        monkeypatch,
    ) -> None:
        """An edit committed after the write loaded the question is not lost."""
        question, solution = await _question(db_session)
        team = await _submit(db_session, question, NEW_FLAG, "team")
        await _request(db_session, question)
        load = rejudge.load_question
        calls: list[int] = []
        match = cast(Table, MatchSolution.__table__)

        async def _edit_after_the_write_loads(session, question_id):
            loaded = await load(session, question_id)
            calls.append(1)
            if len(calls) == 2:
                async with sessions() as other:
                    await other.execute(
                        update(match)
                        .where(match.c.id == solution.id)
                        .values(value=NEW_FLAG)
                    )
                    await _request(other, question)
            return loaded

        monkeypatch.setattr(rejudge, "load_question", _edit_after_the_write_loads)
        await run_rejudges(db_session, mock_redis)

        assert await _earned(db_session, team) == 100
        assert await _versions(db_session, question) == (2, 2)

    async def test_busy_submits_retry_the_pass_instead_of_blocking(
        self, db_session: AsyncSession, mock_redis, monkeypatch
    ) -> None:
        question, _ = await _question(db_session)
        await _submit(db_session, question, "nope", "team")
        await _request(db_session, question)
        lock = rejudge.lock_question
        waits: list[str | None] = []

        async def _busy_once(session, question_id, **kw) -> None:
            waits.append(kw.get("timeout"))
            if len(waits) == 1:
                raise LockTimeoutError()
            await lock(session, question_id, **kw)

        monkeypatch.setattr(rejudge, "lock_question", _busy_once)
        await run_rejudges(db_session, mock_redis)

        assert waits == ["5s", "5s"]
        assert await _versions(db_session, question) == (1, 1)


class TestJobFailure:
    async def test_a_failing_verify_is_recorded_and_not_retried(
        self,
        admin_client: tuple[AsyncClient, User],
        db_session: AsyncSession,
        mock_redis,
        monkeypatch,
    ) -> None:
        admin, _ = admin_client
        question, _ = await _question(db_session)
        await _submit(db_session, question, "nope", "team")
        await _request(db_session, question)

        broken = [True]
        verify = MatchSolution.verify

        async def _broken(self: MatchSolution, answer: str, **kw: object) -> bool:
            if broken:
                raise RuntimeError("sandbox crashed")
            return await verify(self, answer, **kw)

        monkeypatch.setattr(MatchSolution, "verify", _broken)
        with pytest.raises(RuntimeError):
            await run_rejudges(db_session, mock_redis)

        status = (await admin.get(f"/admin/question/{question.id}/rejudge")).json()
        assert status["data"]["failed"] is True
        assert status["data"]["pending"] is False
        assert await requeue_pending(db_session, mock_redis) == 0

        broken.clear()
        resp = await admin.post(f"/admin/question/{question.id}/rejudge")
        await run_rejudges(db_session, mock_redis)

        assert resp.json()["data"] == {
            "pending": True,
            "failed": False,
            "done": None,
            "total": None,
        }
        assert await _versions(db_session, question) == (2, 2)
