"""question rejudge versions and submissions by question

Revision ID: 7c2e9a4b1d63
Revises: b5d81f3e6a27
Create Date: 2026-12-10 16:40:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "7c2e9a4b1d63"
down_revision: str | None = "b5d81f3e6a27"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_VERSIONS = ("rejudge_requested", "rejudge_completed")
_INDEX = "ix_submissions_question_created"


def upgrade() -> None:
    """Upgrade schema."""
    for column in _VERSIONS:
        op.add_column(
            "questions",
            sa.Column(column, sa.Integer(), server_default="0", nullable=False),
        )
    op.add_column(
        "questions",
        sa.Column(
            "rejudge_failed", sa.Boolean(), server_default="false", nullable=False
        ),
    )
    op.create_index(_INDEX, "submissions", ["question_id", "created_at"])


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(_INDEX, table_name="submissions")
    for column in ("rejudge_failed", *_VERSIONS):
        op.drop_column("questions", column)
