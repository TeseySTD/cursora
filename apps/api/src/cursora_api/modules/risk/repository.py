"""Persistence layer of the risk module: database access via SQLAlchemy sessions."""

from datetime import datetime

from sqlalchemy import String, any_, bindparam, func, select
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.ext.asyncio import AsyncSession

from cursora_api.modules.risk.models import RiskDecision


class DecisionRepository:
    """Reads and writes ``decisions`` rows."""

    def __init__(self, db: AsyncSession) -> None:
        self._db = db

    async def add(self, decision: RiskDecision) -> None:
        self._db.add(decision)
        await self._db.commit()

    async def count_since(self, session_ids: list[str], since: datetime) -> int:
        """Assessments of any of ``session_ids`` made after ``since``."""
        if not session_ids:
            return 0
        # One array parameter, however many sessions an IP opened.
        ids = bindparam("session_ids", session_ids, type_=ARRAY(String))
        count = await self._db.scalar(
            select(func.count())
            .select_from(RiskDecision)
            .where(RiskDecision.session_id == any_(ids), RiskDecision.created_at > since)
        )
        return count or 0
