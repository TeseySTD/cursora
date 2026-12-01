"""POST /v1/risk/assess over HTTP, with the database replaced by in-memory repositories.

The CAPTHCA-18 acceptance criteria on the MVP contract: AC1 allow without a challenge, AC2
challenge, AC3 a temporary block, AC4 no decision without a live session.
"""

from datetime import UTC, datetime, timedelta
from email.utils import format_datetime

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from support.risk import HUMAN_MOVES, InMemoryDecisionRepository
from support.sessions import FakeClock, InMemorySessionRepository, session_cookie, with_session
from support.tenant import InMemorySiteRepository

from cursora_api.modules.risk.ml_sklearn import NullScorer
from cursora_api.modules.risk.router import get_assessment_service
from cursora_api.modules.risk.service import AssessmentService
from cursora_api.modules.sessions.models import SessionState, SignalBatch, WidgetSession
from cursora_api.modules.sessions.service import SessionService
from cursora_api.modules.tenant.models import Site
from cursora_api.modules.tenant.service import TenantService

NOW = datetime(2026, 11, 30, 12, 0, tzinfo=UTC)
URL = "/v1/risk/assess"
INITIAL = {"stage": "initial"}
BROWSER = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64; rv:145.0) Gecko/20100101 Firefox/145.0",
    "Accept-Language": "uk-UA,uk;q=0.9,en;q=0.8",
}
SCRIPTED = {"User-Agent": "python-requests/2.32.3"}
ENV_WEBDRIVER = {
    "type": "env",
    "t": 0,
    "viewport": {"width": 1280, "height": 720},
    "devicePixelRatio": 1,
    "maxTouchPoints": 0,
    "webdriver": True,
    "cookieEnabled": True,
}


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
    app.dependency_overrides[get_assessment_service] = lambda: AssessmentService(
        decisions, sessions, tenant, NullScorer(), clock=clock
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
        failed_attempts=0,
    )
    await session_rows.add(session)
    return session


def _store_webdriver(rows: InMemorySessionRepository, session: WidgetSession) -> None:
    rows.batches.append(
        SignalBatch(
            session_id=session.id,
            site_id=session.site_id,
            received_at=NOW,
            payload={"t": 1200.0, "signals": [ENV_WEBDRIVER, *HUMAN_MOVES]},
            signal_count=1 + len(HUMAN_MOVES),
        )
    )


async def test_low_risk_visitor_is_allowed_without_a_challenge(
    client: AsyncClient, session: WidgetSession, decisions: InMemoryDecisionRepository
) -> None:
    response = await client.post(URL, json=INITIAL, headers={**with_session(session.id), **BROWSER})

    assert response.status_code == 200
    assert response.json() == {"decision": "allow", "state": "verified"}
    assert "set-cookie" not in response.headers
    assert [(row.decision, row.stage) for row in decisions.rows] == [("allow", "initial")]


async def test_medium_risk_visitor_is_challenged(
    client: AsyncClient, session: WidgetSession, session_rows: InMemorySessionRepository
) -> None:
    _store_webdriver(session_rows, session)

    response = await client.post(URL, json=INITIAL, headers={**with_session(session.id), **BROWSER})

    assert response.json() == {"decision": "challenge", "state": "challenge_required"}
    assert session.state is SessionState.CHALLENGE_REQUIRED


async def test_high_risk_visitor_is_blocked_for_10_minutes(
    client: AsyncClient, session: WidgetSession, decisions: InMemoryDecisionRepository
) -> None:
    # Signals sent with the checkbox count too.
    body = {"stage": "checkbox", "signals": [ENV_WEBDRIVER, *HUMAN_MOVES]}

    response = await client.post(URL, json=body, headers={**with_session(session.id), **SCRIPTED})

    assert response.status_code == 200
    assert response.json() == {"decision": "block", "state": "blocked"}
    # The cookie is set again so it expires with the block, not with the old expiry.
    block_end = NOW + timedelta(minutes=10)
    cookie = session_cookie(response)
    assert cookie.value == session.id
    assert cookie["expires"] == format_datetime(block_end, usegmt=True)
    assert cookie["httponly"]
    assert session.expires_at == block_end
    assert decisions.rows[0].reasons == ["webdriver", "bot_ua", "no_accept_language"]


async def test_blocked_session_asking_again_gets_block_without_a_new_record(
    client: AsyncClient,
    session: WidgetSession,
    session_rows: InMemorySessionRepository,
    decisions: InMemoryDecisionRepository,
) -> None:
    _store_webdriver(session_rows, session)
    await client.post(URL, json=INITIAL, headers={**with_session(session.id), **SCRIPTED})

    again = await client.post(URL, json=INITIAL, headers={**with_session(session.id), **BROWSER})

    assert again.json() == {"decision": "block", "state": "blocked"}
    assert "set-cookie" not in again.headers
    assert len(decisions.rows) == 1


async def test_without_a_cookie_there_is_no_assessment(
    client: AsyncClient, decisions: InMemoryDecisionRepository
) -> None:
    response = await client.post(URL, json=INITIAL, headers=BROWSER)

    assert response.status_code == 401
    assert response.json() == {"detail": "No live session"}
    assert decisions.rows == []


@pytest.mark.parametrize("expired", [True, False], ids=["expired", "unknown"])
async def test_expired_or_unknown_session_gets_no_assessment(
    client: AsyncClient,
    session: WidgetSession,
    clock: FakeClock,
    decisions: InMemoryDecisionRepository,
    expired: bool,
) -> None:
    clock.now = session.expires_at
    session_id = session.id if expired else "forged-session-id"

    response = await client.post(URL, json=INITIAL, headers={**with_session(session_id), **BROWSER})

    assert response.status_code == 401
    assert decisions.rows == []
    assert session.state is SessionState.NEW


async def test_response_reveals_no_session_id_score_or_rules(
    client: AsyncClient, session: WidgetSession
) -> None:
    response = await client.post(
        URL, json=INITIAL, headers={**with_session(session.id), **SCRIPTED}
    )

    assert set(response.json()) == {"decision", "state"}
    assert session.id not in response.text
    assert "score" not in response.text
    assert "bot_ua" not in response.text


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"stage": "challenge"},
        {"stage": "initial", "extra": 1},
        {"stage": "checkbox", "signals": [{"type": "key", "t": 1, "key": "a"}]},
    ],
    ids=["no-stage", "challenge-stage", "extra-field", "unknown-signal"],
)
async def test_invalid_body_gets_422(
    client: AsyncClient,
    session: WidgetSession,
    decisions: InMemoryDecisionRepository,
    body: dict[str, object],
) -> None:
    response = await client.post(URL, json=body, headers={**with_session(session.id), **BROWSER})

    assert response.status_code == 422
    assert decisions.rows == []
