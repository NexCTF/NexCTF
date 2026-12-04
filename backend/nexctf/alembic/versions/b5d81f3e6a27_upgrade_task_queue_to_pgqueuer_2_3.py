"""upgrade the task queue to pgqueuer 2.3

Revision ID: b5d81f3e6a27
Revises: e2a7c4b9d013
Create Date: 2026-12-04 12:00:00.000000

"""

from collections.abc import Sequence
from typing import cast

import asyncpg
from alembic import op
from pgqueuer.db import AsyncpgDriver
from sqlalchemy.util import await_only

from nexctf.tasks.queue import DB_SETTINGS, build_queries

# revision identifiers, used by Alembic.
revision: str = "b5d81f3e6a27"
down_revision: str | None = "e2a7c4b9d013"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _driver() -> AsyncpgDriver:
    """Wrap the migration's own asyncpg connection, inside its transaction."""
    return AsyncpgDriver(
        cast(asyncpg.Connection, op.get_bind().connection.driver_connection)
    )


def upgrade() -> None:
    """Converge the queue schema onto pgqueuer 2.3's (cancel column, dequeue index)."""
    await_only(build_queries(_driver()).apply_upgrade())


def downgrade() -> None:
    """Restore pgqueuer 2.2's dequeue index and drop the cancel column."""
    schema = DB_SETTINGS.db_schema
    queue = DB_SETTINGS.queue_table
    status = DB_SETTINGS.queue_status_type
    op.execute(f"DROP INDEX IF EXISTS {schema}.{queue}_ep_prio_id_idx")
    op.execute(
        f"CREATE INDEX {queue}_ep_prio_id_idx ON {schema}.{queue} "
        f"USING btree (entrypoint, priority DESC, id) "
        f"WHERE (status = 'queued'::{schema}.{status})"
    )
    op.execute(f"ALTER TABLE {schema}.{queue} DROP COLUMN IF EXISTS cancel_requested")
