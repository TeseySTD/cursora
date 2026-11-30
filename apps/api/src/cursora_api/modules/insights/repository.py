"""Persistence layer of the insights module: database access via SQLAlchemy sessions."""

import datetime as dt
from typing import NamedTuple

from sqlalchemy import Date, cast, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from cursora_api.modules.risk.evaluator import Decision
from cursora_api.modules.risk.models import RiskDecision


class DayCounts(NamedTuple):
    date: dt.date
    allow: int
    challenge: int
    block: int


class InsightsRepository:
    """Read-only aggregates over ``decisions``. Never selects session ids or IPs."""

    def __init__(self, db: AsyncSession) -> None:
        self._db = db

    async def daily_counts(
        self, site_id: int, since: dt.datetime, until: dt.datetime
    ) -> list[DayCounts]:
        """Decisions of a site in ``[since, until)`` counted per UTC day, in one query.

        Days without rows are absent from the result.
        """
        day = cast(func.timezone("UTC", RiskDecision.created_at), Date).label("day")
        statement = (
            select(
                day,
                func.count().filter(RiskDecision.decision == Decision.ALLOW),
                func.count().filter(RiskDecision.decision == Decision.CHALLENGE),
                func.count().filter(RiskDecision.decision == Decision.BLOCK),
            )
            .where(
                RiskDecision.site_id == site_id,
                RiskDecision.created_at >= since,
                RiskDecision.created_at < until,
            )
            .group_by(day)
            .order_by(day)
        )
        return [DayCounts(*row) for row in await self._db.execute(statement)]
