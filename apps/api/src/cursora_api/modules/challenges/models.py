"""ORM models of the challenges module (subclasses of cursora_api.core.db.Base)."""

from datetime import datetime
from enum import StrEnum

from sqlalchemy import BigInteger, DateTime, Enum, ForeignKey, Identity, String
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from cursora_api.core.db import Base

# Same length as the session id column in the sessions module.
SESSION_ID_MAX_LENGTH = 64


class ChallengeStatus(StrEnum):
    PENDING = "pending"
    PASSED = "passed"
    FAILED = "failed"


class Challenge(Base):
    """One route CAPTCHA issued to a session: the polyline the visitor has to follow.

    TODO(team): the daily clean-up of expired challenges.
    """

    __tablename__ = "challenges"

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    session_id: Mapped[str] = mapped_column(
        # Challenges are short-lived and meaningless without their session, unlike signals.
        String(SESSION_ID_MAX_LENGTH),
        ForeignKey("widget_sessions.id", ondelete="CASCADE"),
        index=True,
    )
    # [[x, y], ...] in canvas coordinates.
    route: Mapped[list[list[float]]] = mapped_column(JSONB)
    issued_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[ChallengeStatus] = mapped_column(
        Enum(
            ChallengeStatus,
            name="status",
            native_enum=False,
            create_constraint=True,
            length=16,
            values_callable=lambda statuses: [status.value for status in statuses],
        ),
        default=ChallengeStatus.PENDING,
    )
