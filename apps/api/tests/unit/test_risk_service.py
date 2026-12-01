"""AssessmentService with in-memory repositories: inputs gathered, decisions stored and applied."""

from datetime import UTC, datetime, timedelta
from ipaddress import IPv4Address, IPv4Network, IPv6Address, IPv6Network
from typing import Any

import pytest
from support.risk import HUMAN_MOVES, InMemoryDecisionRepository
from support.sessions import FakeClock, InMemorySessionRepository
from support.tenant import InMemorySiteRepository

from cursora_api.core.client_ip import hash_ip
from cursora_api.modules.risk import service as risk_service
from cursora_api.modules.risk.decision import AssessmentStage, Decision
from cursora_api.modules.risk.ml_sklearn import NullScorer
from cursora_api.modules.risk.service import AssessmentService, RequestSignals
from cursora_api.modules.sessions.models import SessionState, SignalBatch, WidgetSession
from cursora_api.modules.sessions.service import SessionInvalidError, SessionService
from cursora_api.modules.tenant.models import Site
from cursora_api.modules.tenant.service import TenantService

NOW = datetime(2026, 11, 30, 12, 0, tzinfo=UTC)
IP = IPv4Address("198.51.100.7")
KEY = "test-key"
INITIAL, CHECKBOX = AssessmentStage.INITIAL, AssessmentStage.CHECKBOX
BROWSER_UA = "Mozilla/5.0 (X11; Linux x86_64; rv:145.0) Gecko/20100101 Firefox/145.0"
ENV_WEBDRIVER = {"type": "env", "t": 0.0, "webdriver": True}


def request_from(
    ip: IPv4Address | IPv6Address | None = IP,
    *,
    user_agent: str | None = BROWSER_UA,
    accept_language: str | None = "en",
) -> RequestSignals:
    return RequestSignals(
        client_ip=ip,
        ip_hash=None if ip is None else hash_ip(ip, KEY),
        user_agent=user_agent,
        accept_language=accept_language,
    )


BROWSER = request_from()
SCRIPTED = request_from(user_agent="python-requests/2.32.3", accept_language=None)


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
def sessions(
    session_rows: InMemorySessionRepository, tenant: TenantService, clock: FakeClock
) -> SessionService:
    return SessionService(session_rows, tenant, ttl=timedelta(minutes=30), clock=clock)


@pytest.fixture
def decisions() -> InMemoryDecisionRepository:
    return InMemoryDecisionRepository()


@pytest.fixture
def service(
    decisions: InMemoryDecisionRepository,
    sessions: SessionService,
    tenant: TenantService,
    clock: FakeClock,
) -> AssessmentService:
    return AssessmentService(decisions, sessions, tenant, NullScorer(), clock=clock)


async def _new_session(
    sessions: SessionService, site: Site, ip: IPv4Address | IPv6Address | None = IP
) -> WidgetSession:
    ip_hash = None if ip is None else hash_ip(ip, KEY)
    session, _ = await sessions.get_or_create(None, site.site_key, ip_hash=ip_hash)
    return session


def _store_env(rows: InMemorySessionRepository, session: WidgetSession) -> None:
    rows.batches.append(
        SignalBatch(
            session_id=session.id,
            site_id=session.site_id,
            received_at=NOW,
            payload={"t": 1.0, "signals": [ENV_WEBDRIVER]},
            signal_count=1,
        )
    )


async def test_assessment_is_stored_with_stage_reasons_and_the_ip_prefix_only(
    service: AssessmentService,
    sessions: SessionService,
    decisions: InMemoryDecisionRepository,
    site: Site,
) -> None:
    session = await _new_session(sessions, site)

    outcome = await service.assess(
        session.id, INITIAL, HUMAN_MOVES, request_from(accept_language=None)
    )

    assert outcome.decision is Decision.ALLOW
    [row] = decisions.rows
    assert row.session_id == session.id
    assert row.site_id == site.id
    assert row.decision is Decision.ALLOW
    assert row.stage is INITIAL
    assert row.score == pytest.approx(0.2)
    assert row.reasons == ["no_accept_language"]
    assert row.ml_score is None
    assert row.sensitivity == 50
    assert row.ip_prefix == IPv4Network("198.51.100.0/24")
    assert row.created_at == NOW
    assert IP not in vars(row).values()


async def test_ipv6_prefix_is_a_48(
    service: AssessmentService,
    sessions: SessionService,
    decisions: InMemoryDecisionRepository,
    site: Site,
) -> None:
    ip = IPv6Address("2001:db8:1:2::7")
    session = await _new_session(sessions, site, ip)

    await service.assess(session.id, INITIAL, [], request_from(ip))

    assert decisions.rows[0].ip_prefix == IPv6Network("2001:db8:1::/48")


async def test_site_sensitivity_is_used_and_recorded(
    service: AssessmentService,
    sessions: SessionService,
    decisions: InMemoryDecisionRepository,
    site: Site,
) -> None:
    site.sensitivity = 100
    session = await _new_session(sessions, site)

    # no_accept_language alone (0.2) is allowed at 50 and challenged at 100.
    outcome = await service.assess(session.id, INITIAL, [], request_from(accept_language=None))

    assert outcome.decision is Decision.CHALLENGE
    assert decisions.rows[0].sensitivity == 100


async def test_without_a_client_ip_nothing_is_counted_and_no_prefix_stored(
    service: AssessmentService,
    sessions: SessionService,
    decisions: InMemoryDecisionRepository,
    site: Site,
) -> None:
    session = await _new_session(sessions, site, ip=None)

    outcome = await service.assess(session.id, INITIAL, [], request_from(ip=None))

    assert outcome.decision is Decision.ALLOW
    assert decisions.rows[0].ip_prefix is None


async def test_more_than_20_assessments_from_one_ip_in_a_minute_fire_the_rate_rule(
    service: AssessmentService,
    sessions: SessionService,
    decisions: InMemoryDecisionRepository,
    clock: FakeClock,
    site: Site,
) -> None:
    for _ in range(21):
        session = await _new_session(sessions, site)
        await service.assess(session.id, INITIAL, HUMAN_MOVES, BROWSER)
        clock.advance(timedelta(seconds=2))

    assert [row.reasons for row in decisions.rows[-2:]] == [[], ["rate"]]
    # 0.3 alone reaches challenge_at (0.30) at sensitivity 50.
    assert decisions.rows[-1].decision is Decision.CHALLENGE


async def test_assessments_outside_the_minute_are_not_counted(
    service: AssessmentService,
    sessions: SessionService,
    decisions: InMemoryDecisionRepository,
    clock: FakeClock,
    site: Site,
) -> None:
    for _ in range(20):
        session = await _new_session(sessions, site)
        await service.assess(session.id, INITIAL, HUMAN_MOVES, BROWSER)
    clock.advance(timedelta(seconds=61))
    session = await _new_session(sessions, site)

    await service.assess(session.id, INITIAL, HUMAN_MOVES, BROWSER)

    assert decisions.rows[-1].reasons == []


async def test_webdriver_comes_from_the_stored_env_signal(
    service: AssessmentService,
    sessions: SessionService,
    session_rows: InMemorySessionRepository,
    site: Site,
) -> None:
    session = await _new_session(sessions, site)
    _store_env(session_rows, session)

    outcome = await service.assess(session.id, INITIAL, HUMAN_MOVES, BROWSER)

    # webdriver alone (0.6) is a challenge at sensitivity 50.
    assert outcome.decision is Decision.CHALLENGE
    assert outcome.session.state is SessionState.CHALLENGE_REQUIRED


async def test_webdriver_comes_from_the_signals_sent_with_the_checkbox(
    service: AssessmentService, sessions: SessionService, site: Site
) -> None:
    session = await _new_session(sessions, site)

    outcome = await service.assess(session.id, CHECKBOX, [ENV_WEBDRIVER, *HUMAN_MOVES], BROWSER)

    assert outcome.decision is Decision.CHALLENGE


async def test_behavioural_features_reach_the_rules(
    service: AssessmentService,
    sessions: SessionService,
    session_rows: InMemorySessionRepository,
    decisions: InMemoryDecisionRepository,
    site: Site,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = await _new_session(sessions, site)
    move = {"type": "move", "t": 900.0, "x": 1.0, "y": 1.0, "pointer": "mouse"}
    session_rows.batches.append(
        SignalBatch(
            session_id=session.id,
            site_id=site.id,
            received_at=NOW,
            payload={"t": 1000.0, "signals": [move]},
            signal_count=1,
        )
    )
    payloads: list[dict[str, Any]] = []

    def fake_extract(payload: dict[str, Any]) -> dict[str, float]:
        payloads.append(payload)
        return {"n_moves": 0.0, "n_clicks": 1.0, "duration_ms": 400.0}

    monkeypatch.setattr(risk_service, "extract_features", fake_extract)
    click = {"type": "click", "t": 10.0, "x": 1.0, "y": 1.0, "button": 0, "pointer": "mouse"}

    await service.assess(session.id, CHECKBOX, [click], BROWSER)

    # The stored and the sent signals, ordered by time on page, with the request part (§4).
    assert payloads == [
        {
            "signals": [click, move],
            "request": {"user_agent": BROWSER_UA, "accept_language": "en", "requests_last_min": 1},
        }
    ]
    assert decisions.rows[0].reasons == ["low_activity", "no_moves_before_click", "too_fast_page"]


@pytest.mark.parametrize(
    ("request_signals", "env", "decision", "state"),
    [
        (BROWSER, False, Decision.ALLOW, SessionState.VERIFIED),
        (BROWSER, True, Decision.CHALLENGE, SessionState.CHALLENGE_REQUIRED),
        (SCRIPTED, True, Decision.BLOCK, SessionState.BLOCKED),
    ],
    ids=["allow", "challenge", "block"],
)
async def test_new_session_follows_the_decision(
    service: AssessmentService,
    sessions: SessionService,
    session_rows: InMemorySessionRepository,
    site: Site,
    request_signals: RequestSignals,
    env: bool,
    decision: Decision,
    state: SessionState,
) -> None:
    session = await _new_session(sessions, site)
    if env:
        _store_env(session_rows, session)

    outcome = await service.assess(session.id, INITIAL, HUMAN_MOVES, request_signals)

    assert outcome.decision is decision
    assert outcome.session.state is state


async def test_allow_records_when_the_session_was_verified(
    service: AssessmentService, sessions: SessionService, clock: FakeClock, site: Site
) -> None:
    session = await _new_session(sessions, site)
    clock.advance(timedelta(seconds=3))

    outcome = await service.assess(session.id, INITIAL, [], BROWSER)

    assert outcome.session.verified_at == NOW + timedelta(seconds=3)
    assert not outcome.expiry_changed


async def test_block_lasts_10_minutes_from_the_decision(
    service: AssessmentService,
    sessions: SessionService,
    session_rows: InMemorySessionRepository,
    clock: FakeClock,
    site: Site,
) -> None:
    session = await _new_session(sessions, site)
    _store_env(session_rows, session)
    clock.advance(timedelta(minutes=3))

    outcome = await service.assess(session.id, INITIAL, [], SCRIPTED)

    assert outcome.session.expires_at == clock.now + timedelta(minutes=10)
    assert outcome.expiry_changed


async def test_block_ends_and_the_next_visit_gets_a_new_session(
    service: AssessmentService,
    sessions: SessionService,
    session_rows: InMemorySessionRepository,
    clock: FakeClock,
    site: Site,
) -> None:
    session = await _new_session(sessions, site)
    _store_env(session_rows, session)
    await service.assess(session.id, INITIAL, [], SCRIPTED)
    clock.advance(timedelta(minutes=10))

    with pytest.raises(SessionInvalidError):
        await service.assess(session.id, INITIAL, [], BROWSER)
    fresh, created = await sessions.get_or_create(session.id, site.site_key)
    assert created
    assert fresh.state is SessionState.NEW


@pytest.mark.parametrize(
    ("state", "decision"),
    [(SessionState.VERIFIED, Decision.ALLOW), (SessionState.BLOCKED, Decision.BLOCK)],
)
async def test_settled_session_is_answered_from_its_state(
    service: AssessmentService,
    sessions: SessionService,
    decisions: InMemoryDecisionRepository,
    site: Site,
    state: SessionState,
    decision: Decision,
) -> None:
    session = await _new_session(sessions, site)
    session.state = state

    outcome = await service.assess(session.id, CHECKBOX, [ENV_WEBDRIVER], SCRIPTED)

    assert outcome.decision is decision
    assert outcome.session.state is state
    assert not outcome.expiry_changed
    assert decisions.rows == []


async def test_pending_challenge_survives_a_reload_and_passes_at_the_checkbox(
    service: AssessmentService,
    sessions: SessionService,
    decisions: InMemoryDecisionRepository,
    site: Site,
) -> None:
    session = await _new_session(sessions, site)
    session.state = SessionState.CHALLENGE_REQUIRED

    reloaded = await service.assess(session.id, INITIAL, HUMAN_MOVES, BROWSER)
    assert reloaded.decision is Decision.CHALLENGE
    assert reloaded.session.state is SessionState.CHALLENGE_REQUIRED

    ticked = await service.assess(session.id, CHECKBOX, HUMAN_MOVES, BROWSER)
    assert ticked.decision is Decision.ALLOW
    assert ticked.session.state is SessionState.VERIFIED
    assert [row.stage for row in decisions.rows] == [INITIAL, CHECKBOX]


@pytest.mark.parametrize("session_id", [None, "", "unknown"])
async def test_no_assessment_without_a_live_session(
    service: AssessmentService, decisions: InMemoryDecisionRepository, session_id: str | None
) -> None:
    with pytest.raises(SessionInvalidError):
        await service.assess(session_id, INITIAL, [], BROWSER)

    assert decisions.rows == []


async def test_block_applies_to_the_session_not_the_ip(
    service: AssessmentService,
    sessions: SessionService,
    session_rows: InMemorySessionRepository,
    site: Site,
) -> None:
    blocked = await _new_session(sessions, site)
    other = await _new_session(sessions, site)
    _store_env(session_rows, blocked)

    await service.assess(blocked.id, INITIAL, [], SCRIPTED)
    outcome = await service.assess(other.id, INITIAL, [], BROWSER)

    assert outcome.decision is Decision.ALLOW
    assert outcome.session.state is SessionState.VERIFIED


async def test_lost_race_is_answered_from_the_state_the_winner_left(
    service: AssessmentService,
    sessions: SessionService,
    session_rows: InMemorySessionRepository,
    site: Site,
) -> None:
    session = await _new_session(sessions, site)
    original_transition = session_rows.transition

    async def blocked_first(session_id: str, **kwargs: Any) -> WidgetSession | None:
        # Another request blocks the session between this one's assessment and its update.
        await original_transition(
            session_id,
            from_state=SessionState.NEW,
            to_state=SessionState.BLOCKED,
            expires_at=NOW + timedelta(minutes=10),
            verified_at=None,
        )
        return await original_transition(session_id, **kwargs)

    session_rows.transition = blocked_first  # type: ignore[method-assign]

    outcome = await service.assess(session.id, INITIAL, [], BROWSER)

    assert outcome.decision is Decision.BLOCK
    assert outcome.session.state is SessionState.BLOCKED


class FakeScorer:
    """Returns a fixed score and counts the calls."""

    model_version = "fake@1"

    def __init__(self, score: float | None) -> None:
        self._score = score
        self.calls = 0

    def score(self, features: dict[str, float]) -> float | None:
        self.calls += 1
        return self._score


CANVAS = {"width": 320, "height": 160}
CHALLENGE = AssessmentStage.CHALLENGE


def _with_scorer(
    scorer: FakeScorer,
    decisions: InMemoryDecisionRepository,
    sessions: SessionService,
    tenant: TenantService,
    clock: FakeClock,
) -> AssessmentService:
    return AssessmentService(decisions, sessions, tenant, scorer, clock=clock)


@pytest.mark.parametrize("stage", [INITIAL, CHECKBOX])
async def test_the_scorer_is_not_asked_before_the_route_captcha(
    stage: AssessmentStage,
    decisions: InMemoryDecisionRepository,
    sessions: SessionService,
    tenant: TenantService,
    clock: FakeClock,
    site: Site,
) -> None:
    scorer = FakeScorer(0.99)
    service = _with_scorer(scorer, decisions, sessions, tenant, clock)
    session = await _new_session(sessions, site)

    await service.assess(session.id, stage, HUMAN_MOVES, BROWSER)

    assert scorer.calls == 0
    assert decisions.rows[0].ml_score is None


async def test_ml_score_is_stored_at_the_route_captcha(
    decisions: InMemoryDecisionRepository,
    sessions: SessionService,
    tenant: TenantService,
    clock: FakeClock,
    site: Site,
) -> None:
    scorer = FakeScorer(0.2)
    service = _with_scorer(scorer, decisions, sessions, tenant, clock)
    session = await _new_session(sessions, site)

    await service.assess(session.id, CHALLENGE, HUMAN_MOVES, BROWSER, frame=CANVAS)

    [row] = decisions.rows
    assert scorer.calls == 1
    assert row.ml_score == 0.2
    assert row.reasons == []  # rule ids only: the score has its own column
    assert row.score == pytest.approx(0.4 * 0.2)


async def test_no_opinion_leaves_the_rules_alone(
    decisions: InMemoryDecisionRepository,
    sessions: SessionService,
    tenant: TenantService,
    clock: FakeClock,
    site: Site,
) -> None:
    service = _with_scorer(FakeScorer(None), decisions, sessions, tenant, clock)
    session = await _new_session(sessions, site)

    await service.assess(session.id, CHALLENGE, HUMAN_MOVES, BROWSER, frame=CANVAS)

    assert decisions.rows[0].ml_score is None
    assert decisions.rows[0].score == 0.0


async def test_a_high_ml_score_blocks_a_route_that_rules_alone_let_through(
    decisions: InMemoryDecisionRepository,
    sessions: SessionService,
    session_rows: InMemorySessionRepository,
    tenant: TenantService,
    clock: FakeClock,
    site: Site,
) -> None:
    site.sensitivity = 100  # block_at 0.70 after the route
    outcomes = {}
    for name, ml in (("rules only", None), ("ml says bot", 1.0)):
        service = _with_scorer(FakeScorer(ml), decisions, sessions, tenant, clock)
        session = await _new_session(sessions, site)
        _store_env(session_rows, session)  # webdriver: 0.6 from the rules, below 0.70
        outcomes[name] = await service.assess(
            session.id, CHALLENGE, HUMAN_MOVES, BROWSER, frame=CANVAS
        )

    assert outcomes["rules only"].decision is Decision.ALLOW
    # 0.6 * 0.6 + 0.4 * 1.0 = 0.76
    assert outcomes["ml says bot"].decision is Decision.BLOCK
    assert decisions.rows[-1].score == pytest.approx(0.76)
