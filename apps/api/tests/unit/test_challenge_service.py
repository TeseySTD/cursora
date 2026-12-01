"""ChallengeService with in-memory repositories: issuing, answering, attempts and the block."""

from datetime import UTC, datetime, timedelta
from random import Random
from typing import Any

import pytest
from support.challenges import InMemoryChallengeRepository, follow, off_route
from support.risk import HUMAN_MOVES, InMemoryDecisionRepository
from support.sessions import FakeClock, InMemorySessionRepository
from support.tenant import InMemorySiteRepository

from cursora_api.modules.challenges.models import ChallengeStatus
from cursora_api.modules.challenges.route import ROUTE_POINTS, Sample
from cursora_api.modules.challenges.service import (
    AnswerOutcome,
    ChallengeNotAnswerableError,
    ChallengeNotFoundError,
    ChallengeService,
    NotChallengeableError,
)
from cursora_api.modules.risk import service as risk_service
from cursora_api.modules.risk.decision import Decision
from cursora_api.modules.risk.ml_sklearn import NullScorer
from cursora_api.modules.risk.service import BLOCK_DURATION, AssessmentService, RequestSignals
from cursora_api.modules.sessions.models import SessionState, SignalBatch, WidgetSession
from cursora_api.modules.sessions.service import SessionInvalidError, SessionService
from cursora_api.modules.tenant.models import Site
from cursora_api.modules.tenant.service import TenantService

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
BROWSER = RequestSignals(
    client_ip=None,
    ip_hash=None,
    user_agent="Mozilla/5.0 (X11; Linux x86_64; rv:145.0) Gecko/20100101 Firefox/145.0",
    accept_language="uk-UA,uk;q=0.9",
)
# A scripted client: its user agent and the missing language alone make the score a block.
SCRIPTED = RequestSignals(
    client_ip=None, ip_hash=None, user_agent="python-requests/2.32", accept_language=None
)


class Harness:
    def __init__(self) -> None:
        self.clock = FakeClock(NOW)
        self.tenant = TenantService(InMemorySiteRepository())
        self.session_rows = InMemorySessionRepository()
        self.challenges = InMemoryChallengeRepository()
        self.decisions = InMemoryDecisionRepository()
        self.sessions = SessionService(
            self.session_rows, self.tenant, ttl=timedelta(minutes=30), clock=self.clock
        )
        self.service = ChallengeService(
            self.challenges,
            self.sessions,
            AssessmentService(
                self.decisions, self.sessions, self.tenant, NullScorer(), clock=self.clock
            ),
            clock=self.clock,
            rng=Random(7),
        )
        self.site: Site | None = None

    async def session(
        self, state: SessionState = SessionState.CHALLENGE_REQUIRED, *, session_id: str = "a" * 43
    ) -> WidgetSession:
        if self.site is None:
            self.site, _ = await self.tenant.create_site("example.com", [])
        session = WidgetSession(
            id=session_id,
            site_id=self.site.id,
            state=state,
            created_at=NOW,
            expires_at=NOW + timedelta(minutes=30),
            rejected_signal_batches=0,
            failed_attempts=0,
        )
        await self.session_rows.add(session)
        return session

    async def issue(self, session: WidgetSession) -> tuple[int, list[list[float]]]:
        challenge = await self.service.issue(session.id)
        return challenge.id, challenge.route

    async def fail(self, session: WidgetSession) -> AnswerOutcome:
        challenge_id, route = await self.issue(session)
        return await self.service.answer(session.id, challenge_id, off_route(route), BROWSER)


@pytest.fixture
def h() -> Harness:
    return Harness()


async def test_issue_stores_a_pending_route_valid_for_two_minutes(h: Harness) -> None:
    session = await h.session()

    challenge = await h.service.issue(session.id)

    assert challenge.id in h.challenges.rows
    assert challenge.session_id == session.id
    assert challenge.status is ChallengeStatus.PENDING
    assert len(challenge.route) == ROUTE_POINTS
    assert challenge.issued_at == NOW
    assert challenge.expires_at == NOW + timedelta(minutes=2)


@pytest.mark.parametrize("state", [SessionState.NEW, SessionState.VERIFIED, SessionState.BLOCKED])
async def test_issue_only_when_a_challenge_is_required(h: Harness, state: SessionState) -> None:
    session = await h.session(state)

    with pytest.raises(NotChallengeableError):
        await h.service.issue(session.id)
    assert h.challenges.rows == {}


@pytest.mark.parametrize("session_id", [None, "", "unknown"])
async def test_issue_needs_a_live_session(h: Harness, session_id: str | None) -> None:
    await h.session()

    with pytest.raises(SessionInvalidError):
        await h.service.issue(session_id)


async def test_a_new_challenge_fails_the_pending_one(h: Harness) -> None:
    session = await h.session()
    first, _ = await h.issue(session)
    second, _ = await h.issue(session)

    assert h.challenges.rows[first].status is ChallengeStatus.FAILED
    assert h.challenges.rows[second].status is ChallengeStatus.PENDING
    assert session.failed_attempts == 0


async def test_another_sessions_pending_challenge_is_left_alone(h: Harness) -> None:
    mine = await h.session()
    other = await h.session(session_id="b" * 43)
    theirs, _ = await h.issue(other)

    await h.issue(mine)

    assert h.challenges.rows[theirs].status is ChallengeStatus.PENDING


async def test_a_drag_along_the_route_verifies_the_session(h: Harness) -> None:
    session = await h.session()
    challenge_id, route = await h.issue(session)
    h.clock.advance(timedelta(seconds=10))

    outcome = await h.service.answer(session.id, challenge_id, follow(route), BROWSER)

    assert outcome.decision is Decision.ALLOW
    assert outcome.session.state is SessionState.VERIFIED
    assert session.verified_at == h.clock.now
    assert outcome.attempts_left == 3
    assert not outcome.expiry_changed
    assert h.challenges.rows[challenge_id].status is ChallengeStatus.PASSED
    [row] = h.decisions.rows
    assert (row.session_id, row.stage, row.decision) == (session.id, "challenge", "allow")


async def test_a_good_drag_from_a_high_risk_client_is_blocked(h: Harness) -> None:
    session = await h.session()
    # The widget reported a webdriver earlier; with the scripted client that is a block.
    h.session_rows.batches.append(
        SignalBatch(
            session_id=session.id,
            site_id=session.site_id,
            received_at=NOW,
            payload={"t": 1.0, "signals": [{"type": "env", "t": 0, "webdriver": True}]},
            signal_count=1,
        )
    )
    challenge_id, route = await h.issue(session)

    outcome = await h.service.answer(session.id, challenge_id, follow(route), SCRIPTED)

    assert outcome.decision is Decision.BLOCK
    assert outcome.session.state is SessionState.BLOCKED
    assert outcome.session.expires_at == NOW + BLOCK_DURATION
    assert outcome.expiry_changed
    assert h.challenges.rows[challenge_id].status is ChallengeStatus.PASSED


async def test_a_wrong_drag_is_a_failed_attempt(h: Harness) -> None:
    session = await h.session()

    outcome = await h.fail(session)

    assert outcome.decision is Decision.CHALLENGE
    assert outcome.session.state is SessionState.CHALLENGE_REQUIRED
    assert outcome.attempts_left == 2
    assert not outcome.expiry_changed
    assert session.failed_attempts == 1
    assert [c.status for c in h.challenges.rows.values()] == [ChallengeStatus.FAILED]
    # No assessment: the Risk Engine is asked only about a drag that followed the route.
    assert h.decisions.rows == []


async def test_the_third_failed_attempt_blocks_the_session_for_10_minutes(h: Harness) -> None:
    session = await h.session()
    left = []
    for _ in range(2):
        left.append((await h.fail(session)).attempts_left)
        h.clock.advance(timedelta(seconds=5))

    outcome = await h.fail(session)

    assert left == [2, 1]
    assert outcome.decision is Decision.BLOCK
    assert outcome.attempts_left == 0
    assert outcome.session.state is SessionState.BLOCKED
    assert outcome.session.expires_at == h.clock.now + BLOCK_DURATION
    assert outcome.expiry_changed
    assert session.failed_attempts == 3
    with pytest.raises(NotChallengeableError):
        await h.service.issue(session.id)


async def test_a_pass_after_failures_keeps_the_attempts_already_used(h: Harness) -> None:
    session = await h.session()
    await h.fail(session)
    challenge_id, route = await h.issue(session)

    outcome = await h.service.answer(session.id, challenge_id, follow(route), BROWSER)

    assert outcome.session.state is SessionState.VERIFIED
    assert outcome.attempts_left == 2


async def test_unknown_challenge(h: Harness) -> None:
    session = await h.session()

    with pytest.raises(ChallengeNotFoundError):
        await h.service.answer(session.id, 999, [Sample(0, 0, 0)], BROWSER)


async def test_another_sessions_challenge_cannot_be_answered(h: Harness) -> None:
    mine = await h.session()
    other = await h.session(session_id="b" * 43)
    theirs, route = await h.issue(other)

    with pytest.raises(ChallengeNotAnswerableError):
        await h.service.answer(mine.id, theirs, follow(route), BROWSER)
    assert h.challenges.rows[theirs].status is ChallengeStatus.PENDING
    assert mine.failed_attempts == 0


async def test_an_expired_challenge_cannot_be_answered(h: Harness) -> None:
    session = await h.session()
    challenge_id, route = await h.issue(session)
    h.clock.advance(timedelta(minutes=2))

    with pytest.raises(ChallengeNotAnswerableError):
        await h.service.answer(session.id, challenge_id, follow(route), BROWSER)
    assert session.failed_attempts == 0


async def test_a_challenge_is_answered_once(h: Harness) -> None:
    session = await h.session()
    challenge_id, route = await h.issue(session)
    await h.service.answer(session.id, challenge_id, off_route(route), BROWSER)

    with pytest.raises(ChallengeNotAnswerableError):
        await h.service.answer(session.id, challenge_id, follow(route), BROWSER)
    assert session.failed_attempts == 1


async def test_a_replaced_challenge_cannot_be_answered(h: Harness) -> None:
    session = await h.session()
    first, route = await h.issue(session)
    await h.issue(session)

    with pytest.raises(ChallengeNotAnswerableError):
        await h.service.answer(session.id, first, follow(route), BROWSER)


async def test_a_challenge_cannot_be_answered_after_the_session_settled(h: Harness) -> None:
    session = await h.session()
    challenge_id, route = await h.issue(session)
    await h.sessions.transition(session, to=SessionState.VERIFIED, expires_at=session.expires_at)

    with pytest.raises(ChallengeNotAnswerableError):
        await h.service.answer(session.id, challenge_id, follow(route), BROWSER)


async def test_answering_needs_a_live_session(h: Harness) -> None:
    session = await h.session()
    challenge_id, route = await h.issue(session)
    h.clock.advance(timedelta(minutes=31))

    with pytest.raises(SessionInvalidError):
        await h.service.answer(session.id, challenge_id, follow(route), BROWSER)


async def test_a_drag_is_assessed_alone_in_the_canvas_frame(
    h: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    session = await h.session()
    # Moves over the page before the CAPTCHA: page pixels and page time.
    h.session_rows.batches.append(
        SignalBatch(
            session_id=session.id,
            site_id=session.site_id,
            received_at=NOW,
            payload={"t": 1300.0, "signals": HUMAN_MOVES},
            signal_count=len(HUMAN_MOVES),
        )
    )
    payloads: list[dict[str, Any]] = []
    real_extract = risk_service.extract_features

    def spy(payload: dict[str, Any]) -> dict[str, float]:
        payloads.append(payload)
        return real_extract(payload)

    monkeypatch.setattr(risk_service, "extract_features", spy)
    challenge_id, route = await h.issue(session)
    drag = follow(route)

    await h.service.answer(session.id, challenge_id, drag, BROWSER)

    # Canvas pixels timed from pointer-down never mix with the page's signals.
    [payload] = payloads
    assert [(s["t"], s["x"], s["y"]) for s in payload["signals"]] == [(p.t, p.x, p.y) for p in drag]
    assert payload["frame"] == {"width": 320, "height": 160}
