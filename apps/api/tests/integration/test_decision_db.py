"""The decision request end to end against a real PostgreSQL (CAPTHCA-18)."""

from collections.abc import AsyncIterator
from datetime import timedelta
from ipaddress import IPv4Network

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from support.sessions import session_cookie

from cursora_api.modules.risk.decision import Decision
from cursora_api.modules.risk.models import RiskDecision
from cursora_api.modules.sessions.models import SessionState, WidgetSession
from cursora_api.modules.tenant.models import Site

pytestmark = pytest.mark.integration

# 198.51.100.0/24 (TEST-NET-2) is used by no other integration test.
PEER = ("198.51.100.7", 50000)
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


async def test_automated_visitor_is_blocked_and_the_decision_recorded(
    app: FastAPI, site: Site, visitor: AsyncClient
) -> None:
    created = await visitor.post("/v1/sessions", json={"site_key": site.site_key})
    assert created.status_code == 201
    session_id = session_cookie(created).value
    stored = await visitor.post("/v1/sessions/signals", json={"t": 500, "signals": [ENV]})
    assert stored.status_code == 204

    response = await visitor.post(
        "/v1/risk/decision", headers={"User-Agent": "python-requests/2.32.3"}
    )

    assert response.status_code == 200
    assert response.json()["decision"] == "block"
    assert response.json()["state"] == "blocked"
    async with app.state.sessionmaker() as db:
        session = await db.get(WidgetSession, session_id)
        [decision] = (
            await db.scalars(select(RiskDecision).where(RiskDecision.session_id == session_id))
        ).all()
    assert session is not None
    assert session.state is SessionState.BLOCKED
    assert decision.decision is Decision.BLOCK
    assert decision.site_id == site.id
    assert decision.sensitivity == 50
    assert decision.ml_score is None
    assert decision.ip_prefix == IPv4Network("198.51.100.0/24")
    # Blocked for 15 minutes from the decision; the cookie moved with it.
    assert session.expires_at == decision.created_at + timedelta(minutes=15)
    assert session_cookie(response).value == session_id


async def test_browser_visitor_is_verified(app: FastAPI, site: Site, visitor: AsyncClient) -> None:
    created = await visitor.post("/v1/sessions", json={"site_key": site.site_key})
    session_id = session_cookie(created).value

    response = await visitor.post(
        "/v1/risk/decision",
        headers={
            "User-Agent": "Mozilla/5.0 (X11; Linux x86_64; rv:145.0) Gecko/20100101 Firefox/145.0",
            "Accept-Language": "en",
            "Sec-Fetch-Mode": "cors",
        },
    )

    assert response.json()["decision"] == "allow"
    async with app.state.sessionmaker() as db:
        session = await db.get(WidgetSession, session_id)
    assert session is not None and session.state is SessionState.VERIFIED
