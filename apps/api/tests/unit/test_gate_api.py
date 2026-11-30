"""GET /v1/gate/check: 204 verified, 401 anything unusable or not verified yet, 403 blocked."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from support.sessions import InMemorySessionRepository, with_session
from support.tenant import InMemorySiteRepository

from cursora_api.modules.gate.router import SITE_KEY_HEADER, get_gate_service
from cursora_api.modules.gate.service import GateService
from cursora_api.modules.sessions.models import SessionState, WidgetSession
from cursora_api.modules.sessions.service import SessionService
from cursora_api.modules.tenant.models import Site
from cursora_api.modules.tenant.service import TenantService

NOW = datetime(2026, 11, 30, 12, 0, tzinfo=UTC)


class Harness:
    def __init__(self) -> None:
        self.sessions = InMemorySessionRepository()
        self.tenant = TenantService(InMemorySiteRepository())
        self.service = GateService(
            SessionService(
                self.sessions, self.tenant, ttl=timedelta(minutes=30), clock=lambda: NOW
            ),
            self.tenant,
        )

    async def site(self, domain: str) -> Site:
        site, _ = await self.tenant.create_site(domain, [])
        return site

    async def session(
        self, site: Site, state: SessionState, *, expires_in: timedelta = timedelta(minutes=10)
    ) -> str:
        session = WidgetSession(
            id=f"session-{len(self.sessions.rows)}",
            site_id=site.id,
            state=state,
            created_at=NOW - timedelta(minutes=1),
            expires_at=NOW + expires_in,
            rejected_signal_batches=0,
        )
        await self.sessions.add(session)
        return session.id


@pytest.fixture
async def harness(app: FastAPI) -> AsyncIterator[Harness]:
    harness = Harness()
    app.dependency_overrides[get_gate_service] = lambda: harness.service
    yield harness


async def check(client: AsyncClient, site: Site | None, session_id: str | None) -> int:
    headers = with_session(session_id) if session_id else {}
    if site:
        headers[SITE_KEY_HEADER] = site.site_key
    response = await client.get("/v1/gate/check", headers=headers)
    assert response.content == b""
    return response.status_code


async def test_verified_session_passes(client: AsyncClient, harness: Harness) -> None:
    site = await harness.site("example.com")
    session_id = await harness.session(site, SessionState.VERIFIED)
    assert await check(client, site, session_id) == 204


async def test_blocked_session_is_forbidden(client: AsyncClient, harness: Harness) -> None:
    site = await harness.site("example.com")
    session_id = await harness.session(site, SessionState.BLOCKED)
    assert await check(client, site, session_id) == 403


@pytest.mark.parametrize("state", [SessionState.NEW, SessionState.CHALLENGE_REQUIRED])
async def test_unverified_session_is_unauthorized(
    client: AsyncClient, harness: Harness, state: SessionState
) -> None:
    site = await harness.site("example.com")
    session_id = await harness.session(site, state)
    assert await check(client, site, session_id) == 401


async def test_no_cookie_is_unauthorized(client: AsyncClient, harness: Harness) -> None:
    site = await harness.site("example.com")
    assert await check(client, site, None) == 401


async def test_unknown_session_is_unauthorized(client: AsyncClient, harness: Harness) -> None:
    site = await harness.site("example.com")
    assert await check(client, site, "nope") == 401


@pytest.mark.parametrize("state", [SessionState.VERIFIED, SessionState.BLOCKED])
async def test_expired_session_is_unauthorized(
    client: AsyncClient, harness: Harness, state: SessionState
) -> None:
    site = await harness.site("example.com")
    session_id = await harness.session(site, state, expires_in=timedelta(seconds=-1))
    assert await check(client, site, session_id) == 401


async def test_session_of_another_site_is_unauthorized(
    client: AsyncClient, harness: Harness
) -> None:
    site = await harness.site("example.com")
    other = await harness.site("other.example")
    session_id = await harness.session(other, SessionState.VERIFIED)
    assert await check(client, site, session_id) == 401


async def test_missing_or_unknown_site_key_is_unauthorized(
    client: AsyncClient, harness: Harness
) -> None:
    site = await harness.site("example.com")
    session_id = await harness.session(site, SessionState.VERIFIED)
    assert await check(client, None, session_id) == 401
    response = await client.get(
        "/v1/gate/check", headers={**with_session(session_id), SITE_KEY_HEADER: "unknown"}
    )
    assert response.status_code == 401
