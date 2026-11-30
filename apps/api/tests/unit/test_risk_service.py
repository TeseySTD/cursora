"""RiskService with in-memory repositories: assessments gathered and stored, decisions applied."""

from datetime import UTC, datetime, timedelta
from ipaddress import IPv4Address, IPv4Network, IPv6Address, IPv6Network
from typing import Any

import pytest
from support.risk import InMemoryDecisionRepository
from support.sessions import FakeClock, InMemorySessionRepository
from support.tenant import InMemorySiteRepository

from cursora_api.modules.risk.decision import Decision
from cursora_api.modules.risk.rules import RateLimits
from cursora_api.modules.risk.sensitivity import DEFAULT_SENSITIVITY
from cursora_api.modules.risk.service import RateWindows, RequestSignals, RiskService
from cursora_api.modules.sessions.models import SessionState, SignalBatch, WidgetSession
from cursora_api.modules.sessions.service import SessionInvalidError, SessionService
from cursora_api.modules.tenant.models import Site
from cursora_api.modules.tenant.service import TenantService

NOW = datetime(2026, 11, 30, 12, 0, tzinfo=UTC)
IP = IPv4Address("198.51.100.7")
BROWSER_UA = "Mozilla/5.0 (X11; Linux x86_64; rv:145.0) Gecko/20100101 Firefox/145.0"
BROWSER_HEADERS = frozenset({"user-agent", "accept", "accept-language", "sec-fetch-mode"})


def browser_request(ip: IPv4Address | IPv6Address | None = IP) -> RequestSignals:
    return RequestSignals(client_ip=ip, user_agent=BROWSER_UA, header_names=BROWSER_HEADERS)


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock(NOW)


@pytest.fixture
def sites() -> InMemorySiteRepository:
    return InMemorySiteRepository()


@pytest.fixture
def tenant(sites: InMemorySiteRepository) -> TenantService:
    return TenantService(sites)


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
) -> RiskService:
    return RiskService(
        decisions,
        sessions,
        tenant,
        limits=RateLimits(ip_sessions_max=4, network_sessions_max=100),
        windows=RateWindows(ip=timedelta(minutes=1), network=timedelta(minutes=5)),
        clock=clock,
    )


async def _new_session(
    sessions: SessionService, site: Site, ip: IPv4Address | IPv6Address | None = IP
) -> WidgetSession:
    session, _ = await sessions.get_or_create(None, site.site_key, client_ip=ip)
    return session


async def test_assessment_is_stored_with_the_ip_prefix_only(
    service: RiskService,
    sessions: SessionService,
    decisions: InMemoryDecisionRepository,
    site: Site,
) -> None:
    session = await _new_session(sessions, site)

    result = await service.assess(session, browser_request())

    assert result.decision is Decision.ALLOW
    [row] = decisions.rows
    assert row.session_id == session.id
    assert row.site_id == site.id
    assert row.decision is result.decision
    assert row.score == result.score
    assert row.ml_score is None
    assert row.ip_prefix == IPv4Network("198.51.100.0/24")
    assert row.created_at == NOW
    assert IP not in vars(row).values()


async def test_ipv6_prefix_is_a_48(
    service: RiskService,
    sessions: SessionService,
    decisions: InMemoryDecisionRepository,
    site: Site,
) -> None:
    ip = IPv6Address("2001:db8:1:2::7")
    session = await _new_session(sessions, site, ip)

    await service.assess(session, browser_request(ip))

    assert decisions.rows[0].ip_prefix == IPv6Network("2001:db8:1::/48")


async def test_site_sensitivity_is_used_and_recorded(
    service: RiskService,
    sessions: SessionService,
    decisions: InMemoryDecisionRepository,
    site: Site,
) -> None:
    site.sensitivity = 100
    session = await _new_session(sessions, site)
    # Missing Accept-Language alone (0.4) is allowed at 50 but challenged at 100.
    request = RequestSignals(
        client_ip=IP, user_agent=BROWSER_UA, header_names=frozenset({"sec-fetch-mode"})
    )

    result = await service.assess(session, request)

    assert result.decision is Decision.CHALLENGE
    assert decisions.rows[0].sensitivity == 100


async def test_site_without_sensitivity_gets_the_default(
    service: RiskService,
    sessions: SessionService,
    decisions: InMemoryDecisionRepository,
    site: Site,
) -> None:
    assert site.sensitivity is None
    session = await _new_session(sessions, site)

    await service.assess(session, browser_request())

    assert decisions.rows[0].sensitivity == DEFAULT_SENSITIVITY


async def test_without_a_client_ip_nothing_is_counted_and_no_prefix_stored(
    service: RiskService,
    sessions: SessionService,
    decisions: InMemoryDecisionRepository,
    site: Site,
) -> None:
    for _ in range(10):
        session = await _new_session(sessions, site, ip=None)

    result = await service.assess(session, browser_request(ip=None))

    assert result.decision is Decision.ALLOW
    assert decisions.rows[0].ip_prefix is None


async def test_fifth_session_from_one_ip_within_a_minute_is_challenged(
    service: RiskService, sessions: SessionService, clock: FakeClock, site: Site
) -> None:
    results = []
    for _ in range(5):
        session = await _new_session(sessions, site)
        results.append(await service.assess(session, browser_request()))
        clock.advance(timedelta(seconds=10))

    assert [result.decision for result in results] == [Decision.ALLOW] * 4 + [Decision.CHALLENGE]
    assert [hit.rule for hit in results[-1].hits] == ["ip_session_rate"]


async def test_sessions_outside_the_window_are_not_counted(
    service: RiskService, sessions: SessionService, clock: FakeClock, site: Site
) -> None:
    for _ in range(4):
        await _new_session(sessions, site)
    clock.advance(timedelta(minutes=1))
    session = await _new_session(sessions, site)

    result = await service.assess(session, browser_request())

    assert result.decision is Decision.ALLOW


async def test_101st_session_from_a_network_is_challenged(
    service: RiskService, sessions: SessionService, clock: FakeClock, site: Site
) -> None:
    for host in range(1, 101):
        await _new_session(sessions, site, IPv4Address(f"198.51.100.{host}"))
        clock.advance(timedelta(seconds=1))
    session = await _new_session(sessions, site, IPv4Address("198.51.100.200"))

    result = await service.assess(session, browser_request(IPv4Address("198.51.100.200")))

    assert result.decision is Decision.CHALLENGE


async def test_reported_webdriver_and_scripted_client_are_blocked(
    service: RiskService,
    sessions: SessionService,
    session_rows: InMemorySessionRepository,
    site: Site,
) -> None:
    session = await _new_session(sessions, site)
    env = {"type": "env", "t": 0.0, "webdriver": True}
    session_rows.batches.append(
        SignalBatch(
            session_id=session.id,
            site_id=site.id,
            received_at=NOW,
            payload={"t": 1.0, "signals": [env]},
            signal_count=1,
        )
    )
    request = RequestSignals(
        client_ip=IP, user_agent="python-requests/2.32.3", header_names=frozenset({"user-agent"})
    )

    result = await service.assess(session, request)

    assert result.decision is Decision.BLOCK
    assert {hit.rule for hit in result.hits} == {
        "webdriver",
        "automation_user_agent",
        "missing_browser_headers",
    }


async def test_rejected_batches_are_read_from_the_session(
    service: RiskService, sessions: SessionService, site: Site
) -> None:
    session = await _new_session(sessions, site)
    session.rejected_signal_batches = 3

    result = await service.assess(session, browser_request())

    assert [hit.rule for hit in result.hits] == ["rejected_signal_batches"]


async def test_session_awaiting_a_check_is_challenged_again(
    service: RiskService, sessions: SessionService, site: Site
) -> None:
    session = await _new_session(sessions, site)
    session.state = SessionState.CHALLENGE_REQUIRED

    result = await service.assess(session, browser_request())

    assert result.decision is Decision.CHALLENGE


# RiskService.decide: the decision request of CAPTHCA-18.

SCRIPTED = RequestSignals(
    client_ip=IP, user_agent="python-requests/2.32.3", header_names=frozenset({"user-agent"})
)
# Missing Accept-Language (0.4) and a rejected batch (0.3): 0.58, a challenge at sensitivity 50.
MEDIUM = RequestSignals(
    client_ip=IP, user_agent=BROWSER_UA, header_names=frozenset({"user-agent", "sec-fetch-mode"})
)


@pytest.mark.parametrize(
    ("request_signals", "rejected", "decision", "state"),
    [
        (browser_request(), 0, Decision.ALLOW, SessionState.VERIFIED),
        (MEDIUM, 1, Decision.CHALLENGE, SessionState.CHALLENGE_REQUIRED),
        (SCRIPTED, 0, Decision.BLOCK, SessionState.BLOCKED),
    ],
    ids=["allow", "challenge", "block"],
)
async def test_new_session_follows_the_decision(
    service: RiskService,
    sessions: SessionService,
    decisions: InMemoryDecisionRepository,
    site: Site,
    request_signals: RequestSignals,
    rejected: int,
    decision: Decision,
    state: SessionState,
) -> None:
    session = await _new_session(sessions, site)
    session.rejected_signal_batches = rejected

    outcome = await service.decide(session.id, request_signals)

    assert outcome.decision is decision
    assert outcome.session.state is state
    assert [row.decision for row in decisions.rows] == [decision]


async def test_block_lasts_15_minutes_from_the_decision(
    service: RiskService, sessions: SessionService, clock: FakeClock, site: Site
) -> None:
    session = await _new_session(sessions, site)
    clock.advance(timedelta(minutes=3))

    outcome = await service.decide(session.id, SCRIPTED)

    assert outcome.session.expires_at == clock.now + timedelta(minutes=15)
    assert outcome.expiry_changed


async def test_block_ends_and_the_next_visit_gets_a_new_session(
    service: RiskService, sessions: SessionService, clock: FakeClock, site: Site
) -> None:
    session = await _new_session(sessions, site)
    await service.decide(session.id, SCRIPTED)
    clock.advance(timedelta(minutes=15))

    with pytest.raises(SessionInvalidError):
        await service.decide(session.id, browser_request())
    fresh, created = await sessions.get_or_create(session.id, site.site_key, client_ip=IP)
    assert created
    assert fresh.state is SessionState.NEW


async def test_allow_and_challenge_keep_the_expiry(
    service: RiskService, sessions: SessionService, site: Site
) -> None:
    session = await _new_session(sessions, site)
    expires_at = session.expires_at

    outcome = await service.decide(session.id, browser_request())

    assert outcome.session.expires_at == expires_at
    assert not outcome.expiry_changed


@pytest.mark.parametrize(
    ("state", "decision"),
    [(SessionState.VERIFIED, Decision.ALLOW), (SessionState.BLOCKED, Decision.BLOCK)],
)
async def test_settled_session_is_answered_from_its_state(
    service: RiskService,
    sessions: SessionService,
    decisions: InMemoryDecisionRepository,
    site: Site,
    state: SessionState,
    decision: Decision,
) -> None:
    session = await _new_session(sessions, site)
    session.state = state

    # A request that would otherwise be blocked, or allowed: the state wins, nothing is assessed.
    outcome = await service.decide(
        session.id, SCRIPTED if state is SessionState.VERIFIED else browser_request()
    )

    assert outcome.decision is decision
    assert outcome.session.state is state
    assert not outcome.expiry_changed
    assert decisions.rows == []


async def test_session_awaiting_a_check_is_assessed_again(
    service: RiskService,
    sessions: SessionService,
    decisions: InMemoryDecisionRepository,
    site: Site,
) -> None:
    session = await _new_session(sessions, site)
    session.state = SessionState.CHALLENGE_REQUIRED

    outcome = await service.decide(session.id, browser_request())

    assert outcome.decision is Decision.CHALLENGE
    assert outcome.session.state is SessionState.CHALLENGE_REQUIRED
    assert len(decisions.rows) == 1


@pytest.mark.parametrize("session_id", [None, "", "unknown"])
async def test_no_decision_without_a_live_session(
    service: RiskService, decisions: InMemoryDecisionRepository, session_id: str | None
) -> None:
    with pytest.raises(SessionInvalidError):
        await service.decide(session_id, browser_request())

    assert decisions.rows == []


async def test_block_applies_to_the_session_not_the_ip(
    service: RiskService, sessions: SessionService, site: Site
) -> None:
    blocked = await _new_session(sessions, site)
    other = await _new_session(sessions, site)

    await service.decide(blocked.id, SCRIPTED)
    outcome = await service.decide(other.id, browser_request())

    assert outcome.decision is Decision.ALLOW
    assert outcome.session.state is SessionState.VERIFIED


async def test_lost_race_is_answered_from_the_state_the_winner_left(
    service: RiskService,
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
            expires_at=NOW + timedelta(minutes=15),
        )
        return await original_transition(session_id, **kwargs)

    session_rows.transition = blocked_first  # type: ignore[method-assign]

    outcome = await service.decide(session.id, browser_request())

    assert outcome.decision is Decision.BLOCK
    assert outcome.session.state is SessionState.BLOCKED
