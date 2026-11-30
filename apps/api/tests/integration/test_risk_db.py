"""RiskService.assess against a real PostgreSQL."""

from datetime import timedelta
from ipaddress import IPv4Address, IPv4Network

import pytest
from fastapi import FastAPI
from sqlalchemy import select, text

from cursora_api.modules.risk.decision import Decision
from cursora_api.modules.risk.models import RiskDecision
from cursora_api.modules.risk.repository import DecisionRepository
from cursora_api.modules.risk.rules import RateLimits
from cursora_api.modules.risk.service import RateWindows, RequestSignals, RiskService
from cursora_api.modules.sessions.service import SessionService
from cursora_api.modules.tenant.models import Site
from cursora_api.modules.tenant.service import TenantService

pytestmark = pytest.mark.integration

# 203.0.113.0/24 (TEST-NET-3) is used by no other integration test, so the counts are exact.
IP = IPv4Address("203.0.113.7")


async def test_assessment_is_stored_with_a_24_prefix_and_no_full_ip(
    app: FastAPI, site: Site
) -> None:
    async with app.state.sessionmaker() as db:
        sessions = SessionService.for_db(db, ttl=timedelta(minutes=30))
        service = RiskService(
            DecisionRepository(db),
            sessions,
            TenantService.for_db(db),
            limits=RateLimits(),
            windows=RateWindows(ip=timedelta(minutes=1), network=timedelta(minutes=5)),
        )
        session, _ = await sessions.get_or_create(None, site.site_key, client_ip=IP)
        result = await service.assess(
            session,
            RequestSignals(
                client_ip=IP,
                user_agent="Mozilla/5.0 (X11; Linux x86_64; rv:145.0) Gecko/20100101 Firefox/145.0",
                header_names=frozenset({"user-agent", "accept-language", "sec-fetch-mode"}),
            ),
        )

    assert result.decision is Decision.ALLOW
    async with app.state.sessionmaker() as db:
        [stored] = (
            await db.scalars(select(RiskDecision).where(RiskDecision.session_id == session.id))
        ).all()
        # Every column of the row as text: the full address appears in none of them.
        row_text = await db.scalar(
            text("SELECT row_to_json(d)::text FROM decisions d WHERE id = :id"), {"id": stored.id}
        )
        session_ip = await db.scalar(
            text("SELECT host(client_ip) FROM widget_sessions WHERE id = :id"),
            {"id": session.id},
        )
    assert stored.ip_prefix == IPv4Network("203.0.113.0/24")
    assert stored.decision is Decision.ALLOW
    assert stored.sensitivity == 50
    assert stored.ml_score is None
    assert row_text is not None and "203.0.113.7" not in row_text
    assert session_ip == "203.0.113.7"
