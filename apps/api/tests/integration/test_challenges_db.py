"""The route CAPTCHA against a real PostgreSQL: rows, statuses, counters and the block."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import delete, select, update
from support.challenges import follow, off_route
from support.sessions import session_cookie, with_session

from cursora_api.modules.challenges.models import Challenge, ChallengeStatus
from cursora_api.modules.challenges.route import Sample
from cursora_api.modules.risk.models import RiskDecision
from cursora_api.modules.sessions.models import SessionState, WidgetSession
from cursora_api.modules.tenant.models import Site

pytestmark = pytest.mark.integration

ISSUE = "/v1/challenges"
BROWSER = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64; rv:145.0) Gecko/20100101 Firefox/145.0",
    "Accept-Language": "uk-UA,uk;q=0.9",
}


def body(trajectory: list[Sample]) -> dict[str, Any]:
    return {"trajectory": [{"t": s.t, "x": s.x, "y": s.y} for s in trajectory]}


@pytest.fixture
async def headers(client: AsyncClient, app: FastAPI, site: Site) -> AsyncIterator[dict[str, str]]:
    """Request headers of a browser whose session is waiting for a CAPTCHA.

    The session is deleted afterwards, and with it its challenges (cascade).
    """
    response = await client.post("/v1/sessions", json={"site_key": site.site_key})
    session_id = session_cookie(response).value
    async with app.state.sessionmaker() as db:
        await db.execute(
            update(WidgetSession)
            .where(WidgetSession.id == session_id)
            .values(state=SessionState.CHALLENGE_REQUIRED)
        )
        await db.commit()
    yield {**with_session(session_id), **BROWSER}
    async with app.state.sessionmaker() as db:
        await db.execute(delete(WidgetSession).where(WidgetSession.id == session_id))
        await db.commit()


async def _session(app: FastAPI, headers: dict[str, str]) -> WidgetSession:
    session_id = headers["Cookie"].split("=", 1)[1]
    async with app.state.sessionmaker() as db:
        session = await db.get(WidgetSession, session_id, populate_existing=True)
    assert session is not None
    return session


async def _statuses(app: FastAPI, headers: dict[str, str]) -> list[ChallengeStatus]:
    session_id = headers["Cookie"].split("=", 1)[1]
    async with app.state.sessionmaker() as db:
        rows = await db.scalars(
            select(Challenge.status)
            .where(Challenge.session_id == session_id)
            .order_by(Challenge.id)
        )
        return list(rows)


async def test_a_drag_along_the_route_verifies_the_session(
    client: AsyncClient, app: FastAPI, site: Site, headers: dict[str, str]
) -> None:
    issued = await client.post(ISSUE, headers=headers)
    assert issued.status_code == 200
    challenge = issued.json()

    response = await client.post(
        f"{ISSUE}/{challenge['id']}/answer", json=body(follow(challenge["route"])), headers=headers
    )

    assert response.status_code == 200
    assert response.json() == {"decision": "allow", "state": "verified", "attempts_left": 3}
    session = await _session(app, headers)
    assert session.state is SessionState.VERIFIED
    assert session.verified_at is not None
    assert await _statuses(app, headers) == [ChallengeStatus.PASSED]
    async with app.state.sessionmaker() as db:
        stages = list(
            await db.scalars(select(RiskDecision.stage).where(RiskDecision.site_id == site.id))
        )
    assert [str(stage) for stage in stages] == ["challenge"]


async def test_three_wrong_drags_block_the_session(
    client: AsyncClient, app: FastAPI, headers: dict[str, str]
) -> None:
    attempts_left = []
    last = None
    for _ in range(3):
        challenge = (await client.post(ISSUE, headers=headers)).json()
        last = await client.post(
            f"{ISSUE}/{challenge['id']}/answer",
            json=body(off_route(challenge["route"])),
            headers=headers,
        )
        attempts_left.append(last.json()["attempts_left"])

    assert attempts_left == [2, 1, 0]
    assert last is not None
    assert last.json() == {"decision": "block", "state": "blocked", "attempts_left": 0}
    assert "set-cookie" in last.headers
    session = await _session(app, headers)
    assert session.state is SessionState.BLOCKED
    assert session.failed_attempts == 3
    remaining = session.expires_at - datetime.now(UTC)
    assert timedelta(minutes=9) < remaining <= timedelta(minutes=10)
    assert await _statuses(app, headers) == [ChallengeStatus.FAILED] * 3
    assert (await client.post(ISSUE, headers=headers)).status_code == 409


async def test_a_new_challenge_fails_the_pending_one_and_it_cannot_be_answered(
    client: AsyncClient, app: FastAPI, headers: dict[str, str]
) -> None:
    first = (await client.post(ISSUE, headers=headers)).json()
    second = (await client.post(ISSUE, headers=headers)).json()

    assert await _statuses(app, headers) == [ChallengeStatus.FAILED, ChallengeStatus.PENDING]
    stale = await client.post(
        f"{ISSUE}/{first['id']}/answer", json=body(follow(first["route"])), headers=headers
    )
    assert stale.status_code == 409
    assert (await _session(app, headers)).failed_attempts == 0
    assert second["id"] != first["id"]


async def test_unknown_challenge_is_404(client: AsyncClient, headers: dict[str, str]) -> None:
    response = await client.post(
        f"{ISSUE}/999999999/answer", json=body([Sample(0, 1, 1)]), headers=headers
    )
    assert response.status_code == 404
