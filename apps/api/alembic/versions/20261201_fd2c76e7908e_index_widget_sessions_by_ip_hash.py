"""index widget sessions by ip hash

Revision ID: fd2c76e7908e
Revises: 3c1f7a9d2e54
Create Date: 2026-12-01 00:27:06.026933

"""

from collections.abc import Sequence

from alembic import op

revision: str = "fd2c76e7908e"
down_revision: str | Sequence[str] | None = "3c1f7a9d2e54"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # The Risk Engine's rate rule looks up the sessions of one IP hash that were live recently.
    # Not CONCURRENTLY: widget_sessions holds only short-lived sessions, so the build is quick.
    op.create_index(
        "ix_widget_sessions_ip_hash_expires_at",
        "widget_sessions",
        ["ip_hash", "expires_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_widget_sessions_ip_hash_expires_at", table_name="widget_sessions")
