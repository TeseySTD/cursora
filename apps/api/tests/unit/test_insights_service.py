from datetime import UTC, date, datetime

import pytest
from support.insights import InMemoryInsightsRepository
from support.sessions import FakeClock
from support.tenant import InMemorySiteRepository

from cursora_api.modules.insights.repository import DayCounts
from cursora_api.modules.insights.service import InsightsService
from cursora_api.modules.tenant.service import SiteNotFoundError, TenantService

# Late in the UTC day: a local-time bug would show up as a shifted window.
NOW = datetime(2026, 11, 30, 23, 30, tzinfo=UTC)


async def _service(
    rows: list[DayCounts],
) -> tuple[InsightsService, int, InMemoryInsightsRepository]:
    tenant = TenantService(InMemorySiteRepository())
    site, _ = await tenant.create_site("example.com", [])
    repository = InMemoryInsightsRepository(rows)
    return InsightsService(repository, tenant, clock=FakeClock(NOW)), site.id, repository


async def test_days_without_rows_are_zeros_oldest_first() -> None:
    service, site_id, _ = await _service([DayCounts(date(2026, 11, 29), 3, 2, 1)])

    summary = await service.summary(site_id, 3)

    assert [(d.date, d.allow, d.challenge, d.block) for d in summary.daily] == [
        (date(2026, 11, 28), 0, 0, 0),
        (date(2026, 11, 29), 3, 2, 1),
        (date(2026, 11, 30), 0, 0, 0),
    ]
    assert (summary.total, summary.allow, summary.challenge, summary.block) == (6, 3, 2, 1)


async def test_no_data_at_all_is_all_zeros() -> None:
    service, site_id, _ = await _service([])

    summary = await service.summary(site_id, 7)

    assert len(summary.daily) == 7
    assert summary.total == 0


async def test_window_is_whole_utc_days_ending_today() -> None:
    service, site_id, repository = await _service([])

    await service.summary(site_id, 7)

    assert repository.calls == [
        (site_id, datetime(2026, 11, 24, tzinfo=UTC), datetime(2026, 12, 1, tzinfo=UTC))
    ]


async def test_totals_sum_the_daily_counts() -> None:
    rows = [DayCounts(date(2026, 11, 29), 1, 2, 3), DayCounts(date(2026, 11, 30), 10, 20, 30)]
    service, site_id, _ = await _service(rows)

    summary = await service.summary(site_id, 2)

    assert (summary.allow, summary.challenge, summary.block) == (11, 22, 33)
    assert summary.total == 66


async def test_unknown_site() -> None:
    service, _, _ = await _service([])

    with pytest.raises(SiteNotFoundError):
        await service.summary(999, 7)
