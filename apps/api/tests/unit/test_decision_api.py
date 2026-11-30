"""POST /v1/risk/decision over HTTP, with the database replaced by in-memory repositories.

The CAPTHCA-18 acceptance criteria: AC1 allow without a challenge, AC2 challenge, AC3 a
temporary block, AC4 no decision without a live session.
"""

from datetime import UTC, datetime, timedelta
from email.utils import format_datetime

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from support.risk import InMemoryDecisionRepository
from support.sessions import FakeClock, InMemorySessionRepository, session_cookie, with_session
from support.tenant import InMemorySiteRepository

from cursora_api.modules.risk.router import get_risk_service
from cursora_api.modules.risk.rules import RateLimits
from cursora_api.modules.risk.schemas import DecisionResponse
from cursora_api.modules.risk.service import RateWindows, RiskService
from cursora_api.modules.sessions.models import SessionState, WidgetSession
from cursora_api.modules.sessions.service import SessionService
from cursora_api.modules.tenant.models import Site
from cursora_api.modules.tenant.service import TenantService

NOW = datetime(2026, 11, 30, 12, 0, tzinfo=UTC)
URL = "/v1/risk/decision"
BROWSER = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64; rv:145.0) Gecko/20100101 Firefox/145.0",
    "Accept-Language": "uk-UA,uk;q=0.9,en;q=0.8",
    "Sec-Fetch-Mode": "cors",
}
# No Accept-Language (0.4) on a session with a rejected batch (0.3): 0.58, a challenge at 50.
MEDIUM = {"User-Agent": BROWSER["User-Agent"], "Sec-Fetch-Mode": "cors"}
SCRIPTED = {"User-Agent": "python-requests/2.32.3"}


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock(NOW)


@pytest.fixture
def tenant() -> TenantService:
    return TenantService(InMemorySiteRepository())


@pytest.fixture
async def site(tenant: TenantService) -> Site:
    site, _ = await tenant.create_site("example.com", [])
    return site


@pytest.fixture
def session_rows() -> InMemorySessionRepository:
    return InMemorySessionRepository()


@pytest.fixture
def decisions() -> InMemoryDecisionRepository:
    return InMemoryDecisionRepository()


@pytest.fixture(autouse=True)
def _in_memory_risk(
    app: FastAPI,
    session_rows: InMemorySessionRepository,
    decisions: InMemoryDecisionRepository,
    tenant: TenantService,
    clock: FakeClock,
) -> None:
    sessions = SessionService(session_rows, tenant, ttl=timedelta(minutes=30), clock=clock)
    app.dependency_overrides[get_risk_service] = lambda: RiskService(
        decisions,
        sessions,
        tenant,
        limits=RateLimits(),
        windows=RateWindows(ip=timedelta(minutes=1), network=timedelta(minutes=5)),
        clock=clock,
    )


@pytest.fixture
async def session(session_rows: InMemorySessionRepository, site: Site) -> WidgetSession:
    session = WidgetSession(
        id="s" * 43,
        site_id=site.id,
        state=SessionState.NEW,
        created_at=NOW,
        expires_at=NOW + timedelta(minutes=30),
        rejected_signal_batches=0,
        client_ip=None,
    )
    await session_rows.add(session)
    return session


async def test_low_risk_visitor_is_allowed_without_a_challenge(
    client: AsyncClient,
    session: WidgetSession,
    decisions: InMemoryDecisionRepository,
) -> None:
    response = await client.post(URL, headers={**with_session(session.id), **BROWSER})

    assert response.status_code == 200
    assert response.json() == {
        "decision": "allow",
        "state": "verified",
        "expires_at": "2026-11-30T12:30:00Z",
    }
    assert "set-cookie" not in response.headers
    assert [row.decision for row in decisions.rows] == ["allow"]


async def test_medium_risk_visitor_is_challenged(
    client: AsyncClient, session: WidgetSession
) -> None:
    session.rejected_signal_batches = 1

    response = await client.post(URL, headers={**with_session(session.id), **MEDIUM})

    assert response.status_code == 200
    assert response.json()["decision"] == "challenge"
    assert response.json()["state"] == "challenge_required"
    assert session.state is SessionState.CHALLENGE_REQUIRED


async def test_high_risk_visitor_is_blocked_for_15_minutes(
    client: AsyncClient, session: WidgetSession, decisions: InMemoryDecisionRepository
) -> None:
    response = await client.post(URL, headers={**with_session(session.id), **SCRIPTED})

    assert response.status_code == 200
    block_end = NOW + timedelta(minutes=15)
    assert response.json() == {
        "decision": "block",
        "state": "blocked",
        "expires_at": "2026-11-30T12:15:00Z",
    }
    # The cookie is set again so it expires with the block, not with the old expiry.
    cookie = session_cookie(response)
    assert cookie.value == session.id
    assert cookie["expires"] == format_datetime(block_end, usegmt=True)
    assert cookie["httponly"]
    assert session.state is SessionState.BLOCKED
    assert len(decisions.rows) == 1


async def test_blocked_session_asking_again_gets_block_without_a_new_record(
    client: AsyncClient, session: WidgetSession, decisions: InMemoryDecisionRepository
) -> None:
    await client.post(URL, headers={**with_session(session.id), **SCRIPTED})

    again = await client.post(URL, headers={**with_session(session.id), **BROWSER})

    assert again.json()["decision"] == "block"
    assert "set-cookie" not in again.headers
    assert len(decisions.rows) == 1


async def test_without_a_cookie_there_is_no_decision(
    client: AsyncClient, decisions: InMemoryDecisionRepository
) -> None:
    response = await client.post(URL, headers=BROWSER)

    assert response.status_code == 401
    assert response.json() == {"detail": "No live session"}
    assert decisions.rows == []


@pytest.mark.parametrize("expired", [True, False], ids=["expired", "unknown"])
async def test_expired_or_unknown_session_gets_no_decision(
    client: AsyncClient,
    session: WidgetSession,
    clock: FakeClock,
    decisions: InMemoryDecisionRepository,
    expired: bool,
) -> None:
    clock.now = session.expires_at
    session_id = session.id if expired else "forged-session-id"

    response = await client.post(URL, headers={**with_session(session_id), **BROWSER})

    assert response.status_code == 401
    assert decisions.rows == []
    assert session.state is SessionState.NEW


async def test_response_reveals_no_session_id_score_or_rules(
    client: AsyncClient, session: WidgetSession
) -> None:
    response = await client.post(URL, headers={**with_session(session.id), **SCRIPTED})

    assert set(response.json()) == {"decision", "state", "expires_at"}
    assert session.id not in response.text
    assert "score" not in response.text
    assert "automation_user_agent" not in response.text


def test_decision_response_serialises_exactly_three_fields() -> None:
    body = DecisionResponse(
        decision="challenge", state=SessionState.CHALLENGE_REQUIRED, expires_at=NOW
    ).model_dump(mode="json")

    assert body == {
        "decision": "challenge",
        "state": "challenge_required",
        "expires_at": "2026-11-30T12:00:00Z",
    }


def test_decision_route_is_in_the_contract(app: FastAPI) -> None:
    operation = app.openapi()["paths"][URL]["post"]

    assert operation["operationId"] == "risk_request_decision"
    assert "requestBody" not in operation
    assert {"200", "401"} <= set(operation["responses"])
