"""Service layer of the insights module: use cases and business logic."""

import datetime as dt
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Self

from sqlalchemy.ext.asyncio import AsyncSession

from cursora_api.modules.insights.repository import InsightsRepository
from cursora_api.modules.insights.schemas import DailyCounts, SummaryResponse
from cursora_api.modules.tenant.service import TenantService


def utc_now() -> datetime:
    return datetime.now(UTC)


class InsightsService:
    def __init__(
        self,
        repository: InsightsRepository,
        tenant: TenantService,
        *,
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        self._repository = repository
        self._tenant = tenant
        self._clock = clock

    @classmethod
    def for_db(cls, db: AsyncSession) -> Self:
        return cls(InsightsRepository(db), TenantService.for_db(db))

    async def summary(self, site_id: int, days: int) -> SummaryResponse:
        """Assessment counts of the last ``days`` UTC days, today included, oldest day first.

        Raises ``SiteNotFoundError`` for an unknown site, so a wrong id is not shown as zeros.
        """
        await self._tenant.get_site(site_id)
        today = self._clock().astimezone(UTC).date()
        first = today - timedelta(days=days - 1)
        since = datetime.combine(first, dt.time.min, tzinfo=UTC)
        until = datetime.combine(today + timedelta(days=1), dt.time.min, tzinfo=UTC)

        rows = await self._repository.daily_counts(site_id, since, until)
        by_date = {row.date: row for row in rows}
        daily = []
        for offset in range(days):
            day = first + timedelta(days=offset)
            row = by_date.get(day)
            daily.append(
                DailyCounts(date=day, allow=row.allow, challenge=row.challenge, block=row.block)
                if row
                else DailyCounts(date=day, allow=0, challenge=0, block=0)
            )
        allow = sum(day.allow for day in daily)
        challenge = sum(day.challenge for day in daily)
        block = sum(day.block for day in daily)
        return SummaryResponse(
            total=allow + challenge + block,
            allow=allow,
            challenge=challenge,
            block=block,
            daily=daily,
        )
