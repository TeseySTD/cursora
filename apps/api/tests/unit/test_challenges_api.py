"""POST /v1/challenges and /v1/challenges/{id}/answer over HTTP, with in-memory repositories."""

from datetime import UTC, datetime, timedelta
from random import Random
from typing import Any

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from support.challenges import InMemoryChallengeRepository, follow, off_route
from support.risk import InMemoryDecisionRepository
from support.sessions import FakeClock, InMemorySessionRepository, session_cookie, with_session
from support.tenant import InMemorySiteRepository

from cursora_api.modules.challenges.route import Sample
from cursora_api.modules.challenges.router import get_challenge_service
from cursora_api.modules.challenges.service import ChallengeService
from cursora_api.modules.risk.ml_sklearn import NullScorer
from cursora_api.modules.risk.service import AssessmentService
from cursora_api.modules.sessions.models import SessionState, WidgetSession
from cursora_api.modules.sessions.service import SessionService
from cursora_api.modules.tenant.service import TenantService

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
ISSUE = "/v1/challenges"
BROWSER = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64; rv:145.0) Gecko/20100101 Firefox/145.0",
    "Accept-Language": "uk-UA,uk;q=0.9",
}


def body(trajectory: list[Sample]) -> dict[str, Any]:
    return {"trajectory": [{"t": s.t, "x": s.x, "y": s.y} for s in trajectory]}


@pytest.fixture
def session_rows() -> InMemorySessionRepository:
    return InMemorySessionRepository()


@pytest.fixture
def challenges() -> InMemoryChallengeRepository:
    return InMemoryChallengeRepository()


@pytest.fixture(autouse=True)
def _in_memory_challenges(
    app: FastAPI, session_rows: InMemorySessionRepository, challenges: InMemoryChallengeRepository
) -> None:
    clock = FakeClock(NOW)
    tenant = TenantService(InMemorySiteRepository())
    sessions = SessionService(session_rows, tenant, ttl=timedelta(minutes=30), clock=clock)
    service = ChallengeService(
        challenges,
        sessions,
        AssessmentService(
            InMemoryDecisionRepository(), sessions, tenant, NullScorer(), clock=clock
        ),
        clock=clock,
        rng=Random(3),
    )
    app.dependency_overrides[get_challenge_service] = lambda: service
    app.state.tenant = tenant


async def _session(
    app: FastAPI, rows: InMemorySessionRepository, state: SessionState, session_id: str = "s" * 43
) -> WidgetSession:
    site, _ = await app.state.tenant.create_site("example.com", [])
    session = WidgetSession(
        id=session_id,
        site_id=site.id,
        state=state,
        created_at=NOW,
        expires_at=NOW + timedelta(minutes=30),
        rejected_signal_batches=0,
        failed_attempts=0,
    )
    await rows.add(session)
    return session


@pytest.fixture
async def session(app: FastAPI, session_rows: InMemorySessionRepository) -> WidgetSession:
    return await _session(app, session_rows, SessionState.CHALLENGE_REQUIRED)


async def test_issue_returns_the_route_and_the_canvas(
    client: AsyncClient, session: WidgetSession
) -> None:
    response = await client.post(ISSUE, headers=with_session(session.id))

    assert response.status_code == 200
    data = response.json()
    assert set(data) == {"id", "width", "height", "tolerance", "route"}
    assert (data["width"], data["height"], data["tolerance"]) == (320, 160, 22)
    assert len(data["route"]) == 4


@pytest.mark.parametrize("headers", [{}, with_session("unknown")])
async def test_issue_without_a_live_session_is_401(
    client: AsyncClient, headers: dict[str, str]
) -> None:
    assert (await client.post(ISSUE, headers=headers)).status_code == 401


async def test_issue_for_a_session_without_a_challenge_is_409(
    client: AsyncClient, app: FastAPI, session_rows: InMemorySessionRepository
) -> None:
    session = await _session(app, session_rows, SessionState.NEW)

    assert (await client.post(ISSUE, headers=with_session(session.id))).status_code == 409


async def test_answer_along_the_route_verifies(client: AsyncClient, session: WidgetSession) -> None:
    headers = {**with_session(session.id), **BROWSER}
    challenge = (await client.post(ISSUE, headers=headers)).json()

    response = await client.post(
        f"{ISSUE}/{challenge['id']}/answer", json=body(follow(challenge["route"])), headers=headers
    )

    assert response.status_code == 200
    assert response.json() == {"decision": "allow", "state": "verified", "attempts_left": 3}
    assert "set-cookie" not in response.headers


async def test_three_wrong_answers_block_and_move_the_cookie(
    client: AsyncClient, session: WidgetSession
) -> None:
    headers = {**with_session(session.id), **BROWSER}
    answers = []
    for _ in range(3):
        challenge = (await client.post(ISSUE, headers=headers)).json()
        answers.append(
            await client.post(
                f"{ISSUE}/{challenge['id']}/answer",
                json=body(off_route(challenge["route"])),
                headers=headers,
            )
        )

    assert [r.json() for r in answers] == [
        {"decision": "challenge", "state": "challenge_required", "attempts_left": 2},
        {"decision": "challenge", "state": "challenge_required", "attempts_left": 1},
        {"decision": "block", "state": "blocked", "attempts_left": 0},
    ]
    assert "set-cookie" not in answers[0].headers
    # The block ends at 12:10, and the cookie ends with it.
    assert session_cookie(answers[2])["expires"] == "Tue, 01 Dec 2026 12:10:00 GMT"
    assert (await client.post(ISSUE, headers=headers)).status_code == 409


async def test_answer_of_an_unknown_challenge_is_404(
    client: AsyncClient, session: WidgetSession
) -> None:
    response = await client.post(
        f"{ISSUE}/999/answer", json=body([Sample(0, 1, 1)]), headers=with_session(session.id)
    )
    assert response.status_code == 404


async def test_answer_of_another_sessions_challenge_is_409(
    client: AsyncClient,
    app: FastAPI,
    session: WidgetSession,
    session_rows: InMemorySessionRepository,
) -> None:
    other = await _session(app, session_rows, SessionState.CHALLENGE_REQUIRED, "o" * 43)
    challenge = (await client.post(ISSUE, headers=with_session(other.id))).json()

    response = await client.post(
        f"{ISSUE}/{challenge['id']}/answer",
        json=body(follow(challenge["route"])),
        headers=with_session(session.id),
    )

    assert response.status_code == 409


async def test_a_settled_challenge_is_409(client: AsyncClient, session: WidgetSession) -> None:
    headers = {**with_session(session.id), **BROWSER}
    challenge = (await client.post(ISSUE, headers=headers)).json()
    url = f"{ISSUE}/{challenge['id']}/answer"
    await client.post(url, json=body(off_route(challenge["route"])), headers=headers)

    response = await client.post(url, json=body(follow(challenge["route"])), headers=headers)

    assert response.status_code == 409


async def test_answer_without_a_session_is_401(client: AsyncClient) -> None:
    response = await client.post(f"{ISSUE}/1/answer", json=body([Sample(0, 1, 1)]))
    assert response.status_code == 401


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"trajectory": [{"t": 0, "x": 1}]},
        {"trajectory": [{"t": -1, "x": 1, "y": 1}]},
        {"trajectory": [], "extra": 1},
    ],
)
async def test_answer_validates_the_body(
    client: AsyncClient, session: WidgetSession, payload: dict[str, Any]
) -> None:
    response = await client.post(
        f"{ISSUE}/1/answer", json=payload, headers=with_session(session.id)
    )
    assert response.status_code == 422
