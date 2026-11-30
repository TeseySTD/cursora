"""Service layer of the insights module: use cases and business logic."""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from cursora_api.modules.insights.schemas import DailyCounts, SummaryResponse


def utc_now() -> datetime:
    return datetime.now(UTC)


class InsightsService:
    def __init__(self, *, clock: Callable[[], datetime] = utc_now) -> None:
        self._clock = clock

    async def summary(self, site_id: int, days: int) -> SummaryResponse:
        """STUB: fixed daily counts, oldest day first, ending today.

        TODO(team): count the site's ``decisions`` rows per day (T7).
        """
        today = self._clock().date()
        daily = [
            DailyCounts(date=today - timedelta(days=offset), allow=8, challenge=2, block=1)
            for offset in reversed(range(days))
        ]
        return SummaryResponse(
            total=11 * days, allow=8 * days, challenge=2 * days, block=days, daily=daily
        )
