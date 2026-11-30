"""The insights aggregate against a real PostgreSQL."""

from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, timedelta, timezone

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import delete

from cursora_api.modules.insights.repository import DayCounts, InsightsRepository
from cursora_api.modules.risk.decision import AssessmentStage
from cursora_api.modules.risk.evaluator import Decision
from cursora_api.modules.risk.models import RiskDecision
from cursora_api.modules.tenant.models import Site
from cursora_api.modules.tenant.service import TenantService

pytestmark = pytest.mark.integration

SINCE = datetime(2026, 11, 1, tzinfo=UTC)
UNTIL = datetime(2026, 11, 8, tzinfo=UTC)


def _decision(
    site: Site,
    decision: Decision,
    at: datetime,
    stage: AssessmentStage = AssessmentStage.INITIAL,
) -> RiskDecision:
    return RiskDecision(
        session_id="s",
        site_id=site.id,
        decision=decision,
        stage=stage,
        score=0.5,
        sensitivity=50,
        reasons=[],
        created_at=at,
    )


async def _store(app: FastAPI, *rows: RiskDecision) -> None:
    async with app.state.sessionmaker() as db:
        db.add_all(rows)
        await db.commit()


async def _counts(app: FastAPI, site: Site) -> list[DayCounts]:
    async with app.state.sessionmaker() as db:
        return await InsightsRepository(db).daily_counts(site.id, SINCE, UNTIL)


@pytest.fixture
async def other_site(app: FastAPI) -> AsyncIterator[Site]:
    async with app.state.sessionmaker() as db:
        other, _ = await TenantService.for_db(db).create_site("other.example", [])
    yield other
    async with app.state.sessionmaker() as db:
        await db.execute(delete(Site).where(Site.id == other.id))
        await db.commit()


async def test_groups_by_day_and_decision_across_stages(app: FastAPI, site: Site) -> None:
    day = datetime(2026, 11, 3, 10, tzinfo=UTC)
    await _store(
        app,
        _decision(site, Decision.ALLOW, day),
        _decision(site, Decision.ALLOW, day + timedelta(hours=1), AssessmentStage.CHECKBOX),
        _decision(site, Decision.CHALLENGE, day, AssessmentStage.CHECKBOX),
        _decision(site, Decision.BLOCK, day + timedelta(days=2), AssessmentStage.CHALLENGE),
    )

    assert await _counts(app, site) == [
        DayCounts(date(2026, 11, 3), 2, 1, 0),
        DayCounts(date(2026, 11, 5), 0, 0, 1),
    ]


async def test_days_are_utc_whatever_the_timestamp_offset(app: FastAPI, site: Site) -> None:
    plus_three = timezone(timedelta(hours=3))
    await _store(
        app,
        # 23:59:59 UTC on the 3rd, written as 02:59:59+03 on the 4th.
        _decision(site, Decision.ALLOW, datetime(2026, 11, 4, 2, 59, 59, tzinfo=plus_three)),
        _decision(site, Decision.ALLOW, datetime(2026, 11, 4, 0, 0, 0, tzinfo=UTC)),
    )

    assert await _counts(app, site) == [
        DayCounts(date(2026, 11, 3), 1, 0, 0),
        DayCounts(date(2026, 11, 4), 1, 0, 0),
    ]


async def test_window_is_half_open(app: FastAPI, site: Site) -> None:
    await _store(
        app,
        _decision(site, Decision.ALLOW, SINCE - timedelta(microseconds=1)),
        _decision(site, Decision.BLOCK, SINCE),
        _decision(site, Decision.BLOCK, UNTIL - timedelta(microseconds=1)),
        _decision(site, Decision.ALLOW, UNTIL),
    )

    assert await _counts(app, site) == [
        DayCounts(date(2026, 11, 1), 0, 0, 1),
        DayCounts(date(2026, 11, 7), 0, 0, 1),
    ]


async def test_other_sites_are_not_counted(app: FastAPI, site: Site, other_site: Site) -> None:
    await _store(
        app,
        _decision(site, Decision.ALLOW, SINCE),
        _decision(other_site, Decision.BLOCK, SINCE),
    )

    assert await _counts(app, site) == [DayCounts(date(2026, 11, 1), 1, 0, 0)]


async def test_summary_endpoint_zero_fills_and_exposes_aggregates_only(
    client: AsyncClient, app: FastAPI, site: Site
) -> None:
    now = datetime.now(UTC)
    await _store(
        app,
        _decision(site, Decision.ALLOW, now),
        _decision(site, Decision.CHALLENGE, now, AssessmentStage.CHECKBOX),
        _decision(site, Decision.BLOCK, now - timedelta(days=2)),
        _decision(site, Decision.ALLOW, now - timedelta(days=30)),
    )

    response = await client.get("/v1/insights/summary", params={"site_id": site.id, "days": 4})

    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"total", "allow", "challenge", "block", "daily"}
    today = now.astimezone(UTC).date()
    assert [(d["date"], d["allow"], d["challenge"], d["block"]) for d in body["daily"]] == [
        ((today - timedelta(days=3)).isoformat(), 0, 0, 0),
        ((today - timedelta(days=2)).isoformat(), 0, 0, 1),
        ((today - timedelta(days=1)).isoformat(), 0, 0, 0),
        (today.isoformat(), 1, 1, 0),
    ]
    assert (body["total"], body["allow"], body["challenge"], body["block"]) == (3, 1, 1, 1)
    assert "session" not in response.text
    assert "ip" not in {key for day in body["daily"] for key in day}


async def test_summary_of_unknown_site_is_404(client: AsyncClient, site: Site) -> None:
    response = await client.get("/v1/insights/summary", params={"site_id": site.id + 1_000_000})
    assert response.status_code == 404
