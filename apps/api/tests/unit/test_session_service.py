import re
from datetime import UTC, datetime, timedelta

import pytest
from support.sessions import FakeClock, InMemorySessionRepository
from support.tenant import InMemorySiteRepository

from cursora_api.modules.sessions.models import (
    SESSION_ID_MAX_LENGTH,
    USER_AGENT_MAX_LENGTH,
    SessionState,
    WidgetSession,
)
from cursora_api.modules.sessions.service import (
    SessionInvalidError,
    SessionService,
    SiteNotFoundError,
    new_session_id,
)
from cursora_api.modules.tenant.models import Site
from cursora_api.modules.tenant.service import TenantService

NOW = datetime(2026, 10, 24, 12, 0, tzinfo=UTC)
TTL = timedelta(minutes=30)


@pytest.fixture
def repository() -> InMemorySessionRepository:
    return InMemorySessionRepository()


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
def service(
    repository: InMemorySessionRepository, tenant: TenantService, clock: FakeClock
) -> SessionService:
    return SessionService(repository, tenant, ttl=TTL, clock=clock)


def test_session_ids_are_random_and_cookie_safe() -> None:
    ids = {new_session_id() for _ in range(1000)}
    assert len(ids) == 1000
    for session_id in ids:
        assert re.fullmatch(r"[A-Za-z0-9_-]{43}", session_id)
        assert len(session_id) <= SESSION_ID_MAX_LENGTH


async def test_without_id_creates_a_new_session_on_the_site(
    service: SessionService, repository: InMemorySessionRepository, site: Site
) -> None:
    session, created = await service.get_or_create(None, site.site_key)

    assert created
    assert session.site_id == site.id
    assert session.state is SessionState.NEW
    assert session.created_at == NOW
    assert session.expires_at == NOW + TTL
    assert repository.rows == {session.id: session}


async def test_unknown_site_key_is_rejected(
    service: SessionService, repository: InMemorySessionRepository
) -> None:
    with pytest.raises(SiteNotFoundError):
        await service.get_or_create(None, "unknown-site-key")

    assert repository.rows == {}


async def test_live_session_is_reused_as_is(
    service: SessionService, repository: InMemorySessionRepository, clock: FakeClock, site: Site
) -> None:
    session, _ = await service.get_or_create(None, site.site_key)
    session.state = SessionState.VERIFIED
    clock.advance(TTL - timedelta(seconds=1))

    reused, created = await service.get_or_create(session.id, site.site_key)

    assert not created
    assert reused is session
    assert reused.state is SessionState.VERIFIED
    assert reused.expires_at == NOW + TTL
    assert len(repository.rows) == 1


async def test_session_of_another_site_is_not_reused(
    service: SessionService,
    repository: InMemorySessionRepository,
    tenant: TenantService,
    site: Site,
) -> None:
    other_site, _ = await tenant.create_site("other.example", [])
    other, _ = await service.get_or_create(None, other_site.site_key)
    other.state = SessionState.VERIFIED

    session, created = await service.get_or_create(other.id, site.site_key)

    assert created
    assert session.id != other.id
    assert session.site_id == site.id
    assert session.state is SessionState.NEW
    assert repository.rows[other.id] is other
    assert other.state is SessionState.VERIFIED


@pytest.mark.parametrize("age", [TTL, TTL + timedelta(days=1)], ids=["at-expiry", "long-expired"])
async def test_expired_session_is_replaced(
    service: SessionService,
    repository: InMemorySessionRepository,
    clock: FakeClock,
    site: Site,
    age: timedelta,
) -> None:
    old, _ = await service.get_or_create(None, site.site_key)
    old.state = SessionState.VERIFIED
    clock.advance(age)

    session, created = await service.get_or_create(old.id, site.site_key)

    assert created
    assert session.id != old.id
    assert session.state is SessionState.NEW
    assert session.expires_at == clock.now + TTL
    # The old row stays, so its id can never be handed out again.
    assert repository.rows[old.id] is old
    assert old.state is SessionState.VERIFIED


@pytest.mark.parametrize("session_id", ["", "unknown"])
async def test_unknown_id_is_ignored(
    service: SessionService, repository: InMemorySessionRepository, site: Site, session_id: str
) -> None:
    session, created = await service.get_or_create(session_id, site.site_key)

    assert created
    assert session.id != session_id
    assert list(repository.rows) == [session.id]


async def test_new_session_is_bound_to_the_ip_hash_and_user_agent(
    service: SessionService, site: Site
) -> None:
    session, _ = await service.get_or_create(
        None, site.site_key, ip_hash="a" * 64, user_agent="Mozilla/5.0"
    )

    assert session.ip_hash == "a" * 64
    assert session.user_agent == "Mozilla/5.0"
    assert session.failed_attempts == 0
    assert session.verified_at is None


async def test_long_user_agent_is_cut_to_the_column(service: SessionService, site: Site) -> None:
    session, _ = await service.get_or_create(None, site.site_key, user_agent="x" * 2000)

    assert session.user_agent == "x" * USER_AGENT_MAX_LENGTH


async def test_reused_session_keeps_what_it_was_opened_with(
    service: SessionService, site: Site
) -> None:
    session, _ = await service.get_or_create(None, site.site_key, ip_hash="a" * 64)

    reused, created = await service.get_or_create(session.id, site.site_key, ip_hash="b" * 64)

    assert not created
    assert reused.ip_hash == "a" * 64


async def test_require_live_session(service: SessionService, clock: FakeClock, site: Site) -> None:
    session, _ = await service.get_or_create(None, site.site_key)

    assert await service.require_live_session(session.id) is session
    for session_id in (None, "", "unknown"):
        with pytest.raises(SessionInvalidError):
            await service.require_live_session(session_id)
    clock.now = session.expires_at
    with pytest.raises(SessionInvalidError):
        await service.require_live_session(session.id)


async def test_transition_sets_state_and_expiry(service: SessionService, site: Site) -> None:
    session, _ = await service.get_or_create(None, site.site_key)
    block_end = NOW + timedelta(minutes=15)

    moved = await service.transition(session, to=SessionState.BLOCKED, expires_at=block_end)

    assert moved.state is SessionState.BLOCKED
    assert moved.expires_at == block_end
    assert moved.verified_at is None


async def test_transition_to_verified_records_the_time(
    service: SessionService, clock: FakeClock, site: Site
) -> None:
    session, _ = await service.get_or_create(None, site.site_key)
    clock.advance(timedelta(seconds=4))

    moved = await service.transition(
        session, to=SessionState.VERIFIED, expires_at=session.expires_at
    )

    assert moved.state is SessionState.VERIFIED
    assert moved.verified_at == NOW + timedelta(seconds=4)


async def test_stale_transition_does_not_overwrite_a_block(
    service: SessionService, repository: InMemorySessionRepository, site: Site
) -> None:
    session, _ = await service.get_or_create(None, site.site_key)
    # What a parallel request saw: the session still new.
    stale = WidgetSession(
        id=session.id,
        site_id=session.site_id,
        state=SessionState.NEW,
        created_at=session.created_at,
        expires_at=session.expires_at,
    )
    block_end = NOW + timedelta(minutes=15)
    await service.transition(session, to=SessionState.BLOCKED, expires_at=block_end)

    current = await service.transition(
        stale, to=SessionState.CHALLENGE_REQUIRED, expires_at=session.expires_at
    )

    assert current.state is SessionState.BLOCKED
    assert current.expires_at == block_end
    assert repository.rows[session.id].state is SessionState.BLOCKED


async def test_failed_attempts_are_counted_per_session(service: SessionService, site: Site) -> None:
    session, _ = await service.get_or_create(None, site.site_key)
    other, _ = await service.get_or_create(None, site.site_key)

    counts = [await service.record_failed_attempt(session) for _ in range(3)]

    assert counts == [1, 2, 3]
    assert other.failed_attempts == 0


async def test_failed_attempt_of_a_missing_session(service: SessionService, site: Site) -> None:
    session, _ = await service.get_or_create(None, site.site_key)
    session.id = "gone"

    with pytest.raises(SessionInvalidError):
        await service.record_failed_attempt(session)
