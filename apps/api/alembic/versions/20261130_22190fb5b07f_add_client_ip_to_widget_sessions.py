"""add client ip to widget sessions

Revision ID: 22190fb5b07f
Revises: 98f5239bcdab
Create Date: 2026-11-30 23:57:59.435730

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "22190fb5b07f"
down_revision: str | Sequence[str] | None = "98f5239bcdab"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Nullable, no backfill: existing sessions are short-lived and their IP is unknown.
    op.add_column("widget_sessions", sa.Column("client_ip", postgresql.INET(), nullable=True))
    # Not CONCURRENTLY: widget_sessions holds only live, short-lived sessions, so the build is
    # quick and the brief write lock is acceptable.
    op.create_index(
        "ix_widget_sessions_client_ip_created_at",
        "widget_sessions",
        ["client_ip", "created_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_widget_sessions_client_ip_created_at", table_name="widget_sessions")
    op.drop_column("widget_sessions", "client_ip")
