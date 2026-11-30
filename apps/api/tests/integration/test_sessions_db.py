from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from ipaddress import IPv4Address, IPv4Network, IPv6Address, IPv6Network

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import delete, text
from support.explain import Explain
from support.sessions import session_cookie, with_session

from cursora_api.modules.sessions.models import SessionState, SignalBatch, WidgetSession
from cursora_api.modules.sessions.repository import (
    IpSource,
    SessionRepository,
    count_sessions_since_query,
)
from cursora_api.modules.sessions.service import SessionService, new_session_id
from cursora_api.modules.tenant.models import Site
from cursora_api.modules.tenant.service import TenantService

pytestmark = pytest.mark.integration

MOVE = {"type": "move", "t": 1.0, "x": 10.0, "y": 20.0, "pointer": "mouse"}
ENV = {
    "type": "env",
    "t": 0.0,
    "viewport": {"width": 1280, "height": 720},
    "devicePixelRatio": 1.0,
    "maxTouchPoints": 0,
    "webdriver": False,
    "cookieEnabled": True,
}


@pytest.fixture
async def session_ids(app: FastAPI) -> AsyncIterator[list[str]]:
    """Ids of the rows a test touched; deleted afterwards so reruns start clean."""
    ids: list[str] = []
    yield ids
    async with app.state.sessionmaker() as db:
        await db.execute(delete(WidgetSession).where(WidgetSession.id.in_(ids)))
        await db.commit()


async def test_session_is_created_then_reused(
    client: AsyncClient, app: FastAPI, site: Site, session_ids: list[str]
) -> None:
    created = await client.post("/v1/sessions", json={"site_key": site.site_key})
    assert created.status_code == 201
    session_id = session_cookie(created).value
    session_ids.append(session_id)

    reused = await client.post(
        "/v1/sessions", json={"site_key": site.site_key}, headers=with_session(session_id)
    )

    assert reused.status_code == 200
    assert reused.json() == created.json()
    async with app.state.sessionmaker() as db:
        # The enum's value (not its name) is what lands in the column.
        stored = (
            await db.execute(
                text("SELECT state, site_id FROM widget_sessions WHERE id = :id"),
                {"id": session_id},
            )
        ).one()
    assert tuple(stored) == ("new", site.id)


async def test_expired_session_is_replaced(
    client: AsyncClient, app: FastAPI, site: Site, session_ids: list[str]
) -> None:
    now = datetime.now(UTC)
    expired = WidgetSession(
        id=new_session_id(),
        site_id=site.id,
        state=SessionState.VERIFIED,
        created_at=now - timedelta(days=2),
        expires_at=now - timedelta(days=1),
    )
    session_ids.append(expired.id)
    async with app.state.sessionmaker() as db:
        db.add(expired)
        await db.commit()

    response = await client.post(
        "/v1/sessions", json={"site_key": site.site_key}, headers=with_session(expired.id)
    )

    assert response.status_code == 201
    new_id = session_cookie(response).value
    session_ids.append(new_id)
    assert new_id != expired.id
    async with app.state.sessionmaker() as db:
        old = await db.get(WidgetSession, expired.id)
        new = await db.get(WidgetSession, new_id)
    assert old is not None and old.state is SessionState.VERIFIED
    assert new is not None and new.state is SessionState.NEW


async def test_unknown_site_key_gets_404(client: AsyncClient) -> None:
    response = await client.post("/v1/sessions", json={"site_key": "no-such-site"})

    assert response.status_code == 404
    assert "set-cookie" not in response.headers


async def _add_sessions(app: FastAPI, *sessions: WidgetSession) -> None:
    async with app.state.sessionmaker() as db:
        db.add_all(sessions)
        await db.commit()


def _session_from(
    site: Site, ip: IPv4Address | IPv6Address | None, created_at: datetime
) -> WidgetSession:
    return WidgetSession(
        id=new_session_id(),
        site_id=site.id,
        state=SessionState.NEW,
        created_at=created_at,
        expires_at=created_at + timedelta(minutes=30),
        client_ip=ip,
    )


async def test_client_ip_is_stored_as_inet(
    client: AsyncClient, app: FastAPI, site: Site, session_ids: list[str]
) -> None:
    response = await client.post("/v1/sessions", json={"site_key": site.site_key})
    session_id = session_cookie(response).value
    session_ids.append(session_id)

    async with app.state.sessionmaker() as db:
        stored = await db.get(WidgetSession, session_id)
        column_type = await db.scalar(
            text("SELECT pg_typeof(client_ip)::text FROM widget_sessions WHERE id = :id"),
            {"id": session_id},
        )
    assert stored is not None
    # httpx's ASGI transport connects from 127.0.0.1.
    assert stored.client_ip == IPv4Address("127.0.0.1")
    assert column_type == "inet"


async def test_sessions_are_counted_per_ip_and_network_across_sites(
    app: FastAPI, site: Site
) -> None:
    # 192.0.2.0/24 (TEST-NET-1) is used by no other test, so the counts are exact.
    now = datetime.now(UTC)
    since = now - timedelta(minutes=1)
    async with app.state.sessionmaker() as db:
        other_site, _ = await TenantService.for_db(db).create_site("other.example", [])
    try:
        await _add_sessions(
            app,
            _session_from(site, IPv4Address("192.0.2.10"), now - timedelta(seconds=30)),
            _session_from(other_site, IPv4Address("192.0.2.10"), now - timedelta(seconds=10)),
            # Outside the window.
            _session_from(site, IPv4Address("192.0.2.10"), now - timedelta(minutes=2)),
            _session_from(site, IPv4Address("192.0.2.11"), now - timedelta(seconds=30)),
            # Another /24, another IP version, no IP at all.
            _session_from(site, IPv4Address("192.0.3.10"), now - timedelta(seconds=30)),
            _session_from(site, IPv6Address("2001:db8:c0:2::10"), now - timedelta(seconds=30)),
            _session_from(site, None, now - timedelta(seconds=30)),
        )

        async with app.state.sessionmaker() as db:
            repository = SessionRepository(db)
            from_ip = await repository.count_sessions_since(IPv4Address("192.0.2.10"), since)
            from_network = await repository.count_sessions_since(IPv4Network("192.0.2.0/24"), since)
            from_v6_network = await repository.count_sessions_since(
                IPv6Network("2001:db8:c0::/48"), since
            )
    finally:
        async with app.state.sessionmaker() as db:
            await db.execute(delete(Site).where(Site.id == other_site.id))
            await db.commit()

    assert from_ip == 2
    assert from_network == 3
    assert from_v6_network == 1


@pytest.mark.parametrize(
    "source",
    [IPv4Address("192.0.2.10"), IPv4Network("192.0.2.0/24"), IPv6Network("2001:db8:c0::/48")],
    ids=["ip", "ipv4-network", "ipv6-network"],
)
async def test_session_counts_can_use_the_client_ip_index(app: FastAPI, source: IpSource) -> None:
    query = count_sessions_since_query(source, datetime.now(UTC) - timedelta(minutes=5))

    async with app.state.sessionmaker() as db:
        # The table is tiny in tests, so a sequential scan would always win; switching it off
        # shows whether the index can serve the predicate at all.
        await db.execute(text("SET LOCAL enable_seqscan = off"))
        plan = "\n".join((await db.scalars(Explain(query))).all())

    assert "ix_widget_sessions_client_ip_created_at" in plan, plan


async def test_reported_webdriver_reads_the_env_signal(app: FastAPI, site: Site) -> None:
    now = datetime.now(UTC)
    automated, browser, silent = (_session_from(site, None, now) for _ in range(3))
    await _add_sessions(app, automated, browser, silent)

    def env_batch(session: WidgetSession, *, webdriver: bool) -> SignalBatch:
        env = {**ENV, "webdriver": webdriver}
        return SignalBatch(
            session_id=session.id,
            site_id=site.id,
            received_at=now,
            payload={"t": 10.0, "signals": [MOVE, env]},
            signal_count=2,
        )

    async with app.state.sessionmaker() as db:
        db.add_all([env_batch(automated, webdriver=True), env_batch(browser, webdriver=False)])
        await db.commit()
        repository = SessionRepository(db)
        results = [
            await repository.reported_webdriver(session.id)
            for session in (automated, browser, silent)
        ]

    assert results == [True, False, False]


async def test_stale_transition_does_not_overwrite_a_block(app: FastAPI, site: Site) -> None:
    now = datetime.now(UTC)
    session = _session_from(site, None, now)
    await _add_sessions(app, session)
    block_end = now + timedelta(minutes=15)

    # Two parallel requests: the first reads the session while it is still new, the second
    # blocks it, then the first tries to move it on from the state it saw.
    async with app.state.sessionmaker() as first, app.state.sessionmaker() as second:
        service = SessionService.for_db(first, ttl=timedelta(minutes=30))
        seen = await service.require_live_session(session.id)
        assert seen.state is SessionState.NEW
        blocked = await SessionRepository(second).transition(
            session.id,
            from_state=SessionState.NEW,
            to_state=SessionState.BLOCKED,
            expires_at=block_end,
        )

        current = await service.transition(
            seen, to=SessionState.CHALLENGE_REQUIRED, expires_at=now + timedelta(minutes=30)
        )

    assert blocked is not None and blocked.state is SessionState.BLOCKED
    assert current.state is SessionState.BLOCKED
    assert current.expires_at == block_end
    async with app.state.sessionmaker() as db:
        stored = await db.scalar(
            text("SELECT state FROM widget_sessions WHERE id = :id"), {"id": session.id}
        )
    assert stored == "blocked"
