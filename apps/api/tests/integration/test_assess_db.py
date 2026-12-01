"""The assessment request end to end against a real PostgreSQL (CAPTHCA-18, MVP contract)."""

from collections.abc import AsyncIterator
from datetime import timedelta
from ipaddress import IPv4Network

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select, text
from support.risk import HUMAN_MOVES
from support.sessions import session_cookie

from cursora_api.modules.risk.decision import AssessmentStage, Decision
from cursora_api.modules.risk.models import RiskDecision
from cursora_api.modules.sessions.models import SessionState, WidgetSession
from cursora_api.modules.tenant.models import Site

pytestmark = pytest.mark.integration

# 198.51.100.0/24 (TEST-NET-2) is used by no other integration test.
PEER = ("198.51.100.7", 50000)
BROWSER_UA = "Mozilla/5.0 (X11; Linux x86_64; rv:145.0) Gecko/20100101 Firefox/145.0"
ENV = {
    "type": "env",
    "t": 0,
    "viewport": {"width": 1280, "height": 720},
    "devicePixelRatio": 1,
    "maxTouchPoints": 0,
    "webdriver": True,
    "cookieEnabled": True,
}


@pytest.fixture
async def visitor(app: FastAPI) -> AsyncIterator[AsyncClient]:
    """A client connecting from PEER that keeps the session cookie like a browser (over https:
    the cookie is Secure)."""
    transport = ASGITransport(app=app, client=PEER)
    async with AsyncClient(transport=transport, base_url="https://test") as client:
        yield client


async def test_automated_visitor_is_blocked_and_the_assessment_recorded(
    app: FastAPI, site: Site, visitor: AsyncClient
) -> None:
    created = await visitor.post("/v1/sessions", json={"site_key": site.site_key})
    assert created.status_code == 201
    session_id = session_cookie(created).value
    stored = await visitor.post(
        "/v1/sessions/signals", json={"t": 1300, "signals": [ENV, *HUMAN_MOVES]}
    )
    assert stored.status_code == 204

    response = await visitor.post(
        "/v1/risk/assess", json={"stage": "initial"}, headers={"User-Agent": "python-requests/2.32"}
    )

    assert response.json() == {"decision": "block", "state": "blocked"}
    async with app.state.sessionmaker() as db:
        session = await db.get(WidgetSession, session_id)
        [decision] = (
            await db.scalars(select(RiskDecision).where(RiskDecision.session_id == session_id))
        ).all()
        row = await db.scalar(
            text("SELECT row_to_json(d)::text FROM decisions d WHERE id = :id"),
            {"id": decision.id},
        )
    assert session is not None
    assert session.state is SessionState.BLOCKED
    # Blocked for 10 minutes from the assessment; the cookie moved with it.
    assert session.expires_at == decision.created_at + timedelta(minutes=10)
    assert session_cookie(response).value == session_id
    assert decision.decision is Decision.BLOCK
    assert decision.stage is AssessmentStage.INITIAL
    assert decision.reasons == ["webdriver", "bot_ua", "no_accept_language"]
    assert decision.site_id == site.id
    assert decision.sensitivity == 50
    assert decision.ml_score is None
    assert decision.ip_prefix == IPv4Network("198.51.100.0/24")
    assert row is not None and "198.51.100.7" not in row


async def test_browser_visitor_is_verified(app: FastAPI, site: Site, visitor: AsyncClient) -> None:
    created = await visitor.post("/v1/sessions", json={"site_key": site.site_key})
    session_id = session_cookie(created).value

    response = await visitor.post(
        "/v1/risk/assess",
        json={"stage": "initial"},
        headers={"User-Agent": BROWSER_UA, "Accept-Language": "en"},
    )

    assert response.json() == {"decision": "allow", "state": "verified"}
    async with app.state.sessionmaker() as db:
        session = await db.get(WidgetSession, session_id)
    assert session is not None
    assert session.state is SessionState.VERIFIED
    assert session.verified_at is not None


async def test_rate_counts_assessments_of_every_session_of_the_ip(
    app: FastAPI, site: Site, visitor: AsyncClient
) -> None:
    headers = {"User-Agent": BROWSER_UA, "Accept-Language": "en"}
    for _ in range(21):
        visitor.cookies.clear()
        await visitor.post("/v1/sessions", json={"site_key": site.site_key})
        await visitor.post("/v1/sessions/signals", json={"t": 1300, "signals": HUMAN_MOVES})
        last = await visitor.post("/v1/risk/assess", json={"stage": "initial"}, headers=headers)
        assert last.status_code == 200

    async with app.state.sessionmaker() as db:
        reasons = (
            await db.scalars(
                select(RiskDecision.reasons)
                .where(RiskDecision.site_id == site.id)
                .order_by(RiskDecision.id)
            )
        ).all()
    assert reasons[:20] == [[]] * 20
    assert reasons[20] == ["rate"]
