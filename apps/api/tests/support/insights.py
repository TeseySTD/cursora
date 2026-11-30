"""Test doubles for the insights module."""

import datetime as dt

from cursora_api.modules.insights.repository import DayCounts, InsightsRepository


class InMemoryInsightsRepository(InsightsRepository):
    """Returns canned per-day counts, as the database aggregate would for the asked window."""

    def __init__(self, rows: list[DayCounts] | None = None) -> None:
        self.rows = rows or []
        self.calls: list[tuple[int, dt.datetime, dt.datetime]] = []

    async def daily_counts(
        self, site_id: int, since: dt.datetime, until: dt.datetime
    ) -> list[DayCounts]:
        self.calls.append((site_id, since, until))
        return [row for row in self.rows if since.date() <= row.date < until.date()]
