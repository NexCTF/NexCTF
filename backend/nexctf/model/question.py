from __future__ import annotations

from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy import Column, ForeignKey, String, Table
from sqlalchemy import Enum as SAEnum
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from nexctf.enums import InputType

from .base import Base, LabelArray

if TYPE_CHECKING:
    from .challenge import Challenge
    from .file import File
    from .solution import Solution

question_files_table = Table(
    "question_files",
    Base.metadata,
    Column(
        "question_id",
        PG_UUID(as_uuid=True),
        ForeignKey("questions.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column(
        "file_id",
        PG_UUID(as_uuid=True),
        ForeignKey("stored_files.id", ondelete="CASCADE"),
        primary_key=True,
        index=True,
    ),
)


class Question(Base):
    __tablename__ = "questions"

    label: Mapped[str]
    description: Mapped[str | None]
    index: Mapped[int] = mapped_column(default=0)
    points: Mapped[int] = mapped_column(default=100)
    malus: Mapped[int | None]
    max_attempts: Mapped[int | None]
    input_type: Mapped[InputType] = mapped_column(
        SAEnum(InputType, native_enum=False),
        default=InputType.INPUT,
    )
    trap_flags: Mapped[list[str]] = mapped_column(
        ARRAY(String), default=list, server_default="{}"
    )
    # Bumped by every edit that needs a re-judge; the job catches up to it.
    rejudge_requested: Mapped[int] = mapped_column(default=0, server_default="0")
    rejudge_completed: Mapped[int] = mapped_column(default=0, server_default="0")
    # The last re-judge failed; cleared, and retried, by the next request.
    rejudge_failed: Mapped[bool] = mapped_column(default=False, server_default="false")

    hints: Mapped[list[Hint]] = relationship(
        back_populates="question", cascade="save-update, merge, delete"
    )
    solutions: Mapped[list[Solution]] = relationship(
        back_populates="question", cascade="save-update, merge, delete"
    )
    files: Mapped[list[File]] = relationship(
        secondary=question_files_table, order_by="File.name"
    )
    tags: Mapped[LabelArray]

    challenge: Mapped[Challenge] = relationship(back_populates="questions")
    challenge_id: Mapped[UUID] = mapped_column(ForeignKey("challenges.id"))

    @property
    def challenge_title(self) -> str | None:
        return self.challenge.title if self.challenge is not None else None

    @property
    def hint_count(self) -> int:
        return len(self.hints)

    @property
    def solution_count(self) -> int:
        return len(self.solutions)

    @property
    def file_count(self) -> int:
        return len(self.files)

    def is_trap(self, answer: str) -> bool:
        """Return True if *answer* matches one of the question's trap flags."""
        return any(answer.casefold() == t.casefold() for t in self.trap_flags)


class Hint(Base):
    __tablename__ = "hints"

    title: Mapped[str]
    content: Mapped[str]
    cost: Mapped[int] = mapped_column(default=0)
    order: Mapped[int] = mapped_column(default=0)

    question: Mapped[Question] = relationship(back_populates="hints")
    question_id: Mapped[UUID] = mapped_column(ForeignKey("questions.id"))

    @property
    def question_label(self) -> str | None:
        return self.question.label if self.question is not None else None
