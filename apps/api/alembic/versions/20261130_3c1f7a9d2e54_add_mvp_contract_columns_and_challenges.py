"""add MVP contract columns and challenges

Revision ID: 3c1f7a9d2e54
Revises: 98f5239bcdab
Create Date: 2026-11-30 10:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "3c1f7a9d2e54"
down_revision: str | Sequence[str] | None = "98f5239bcdab"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # sites: a display name, and a sensitivity that is never NULL (default 50).
    op.add_column("sites", sa.Column("name", sa.String(length=120), nullable=True))
    op.execute("UPDATE sites SET name = domain")
    op.alter_column("sites", "name", nullable=False)
    op.execute("UPDATE sites SET sensitivity = 50 WHERE sensitivity IS NULL")
    op.alter_column("sites", "sensitivity", server_default="50", nullable=False)

    op.add_column(
        "widget_sessions",
        sa.Column("failed_attempts", sa.Integer(), server_default="0", nullable=False),
    )
    op.add_column(
        "widget_sessions", sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column("widget_sessions", sa.Column("ip_hash", sa.String(length=64), nullable=True))
    op.add_column("widget_sessions", sa.Column("user_agent", sa.String(length=512), nullable=True))

    # Existing assessments were all made before the checkbox, so 'initial' is the right backfill.
    op.add_column(
        "decisions",
        sa.Column("stage", sa.String(length=16), server_default="initial", nullable=False),
    )
    op.create_check_constraint(
        op.f("ck_decisions_stage"), "decisions", "stage IN ('initial', 'checkbox', 'challenge')"
    )
    op.add_column(
        "decisions",
        sa.Column(
            "reasons",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
    )

    op.create_table(
        "challenges",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("session_id", sa.String(length=64), nullable=False),
        sa.Column("route", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("issued_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "status",
            sa.Enum("pending", "passed", "failed", name="status", native_enum=False, length=16),
            nullable=False,
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'passed', 'failed')", name=op.f("ck_challenges_status")
        ),
        sa.ForeignKeyConstraint(
            ["session_id"],
            ["widget_sessions.id"],
            name=op.f("fk_challenges_session_id_widget_sessions"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_challenges")),
    )
    op.create_index(op.f("ix_challenges_session_id"), "challenges", ["session_id"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_challenges_session_id"), table_name="challenges")
    op.drop_table("challenges")

    op.drop_column("decisions", "reasons")
    op.drop_constraint(op.f("ck_decisions_stage"), "decisions", type_="check")
    op.drop_column("decisions", "stage")

    op.drop_column("widget_sessions", "user_agent")
    op.drop_column("widget_sessions", "ip_hash")
    op.drop_column("widget_sessions", "verified_at")
    op.drop_column("widget_sessions", "failed_attempts")

    op.alter_column("sites", "sensitivity", server_default=None, nullable=True)
    op.drop_column("sites", "name")
