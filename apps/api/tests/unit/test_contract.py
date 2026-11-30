"""Service-layer contract tests (TC-SVC-*), tied to NFR-2, NFR-4 and the API contract."""

import json
from datetime import timedelta
from pathlib import Path

from fastapi import FastAPI
from httpx import AsyncClient
from support.sessions import InMemorySessionRepository, session_cookie
from support.tenant import InMemorySiteRepository

from cursora_api.modules.risk.evaluator import AssessmentStage, Decision, RiskEvaluator, RiskInputs
from cursora_api.modules.risk.rules import default_rules
from cursora_api.modules.sessions.router import get_session_service
from cursora_api.modules.sessions.service import SessionService
from cursora_api.modules.tenant.service import TenantService

COMMITTED_OPENAPI = Path(__file__).resolve().parents[4] / "packages/api-client/openapi.json"


def test_tc_svc_01_committed_openapi_matches_the_app(app: FastAPI) -> None:
    """The TS client is generated from the committed spec: it must match the running app."""
    committed = json.loads(COMMITTED_OPENAPI.read_text())
    assert committed["paths"].keys() == app.openapi()["paths"].keys()
    assert committed["components"] == app.openapi()["components"]


async def test_tc_svc_02_session_id_never_in_the_response_body(
    app: FastAPI, client: AsyncClient
) -> None:
    """NFR-4: the id is only in the HttpOnly cookie."""
    repository = InMemorySessionRepository()
    tenant = TenantService(InMemorySiteRepository())
    site, _ = await tenant.create_site("example.com", [])
    app.dependency_overrides[get_session_service] = lambda: SessionService(
        repository, tenant, ttl=timedelta(minutes=30)
    )
    response = await client.post("/v1/sessions", json={"site_key": site.site_key})
    session_id = session_cookie(response).value
    assert session_id
    assert session_id not in response.text
    assert set(response.json()) == {"state", "expires_at"}


def test_tc_svc_04_risk_engine_decides_without_ml() -> None:
    """NFR-2: a decision comes out when the ML score is unavailable."""
    result = RiskEvaluator(default_rules()).evaluate(_INPUTS, sensitivity=50, ml_score=None)
    assert result.decision in set(Decision)


def test_tc_svc_05_higher_sensitivity_is_never_more_lenient() -> None:
    """Sensitivity 0..100: the same input never gets a softer decision at a higher setting."""
    order = {Decision.ALLOW: 0, Decision.CHALLENGE: 1, Decision.BLOCK: 2}
    evaluator = RiskEvaluator(default_rules())
    decisions = [
        evaluator.evaluate(_INPUTS, sensitivity=s, ml_score=0.6).decision for s in (0, 50, 100)
    ]
    assert [order[d] for d in decisions] == sorted(order[d] for d in decisions)


# A checkbox click without Accept-Language: 0.2 from the rules, mixed with the ML score.
_INPUTS = RiskInputs(
    stage=AssessmentStage.CHECKBOX,
    user_agent="Mozilla/5.0 (X11; Linux x86_64; rv:145.0) Gecko/20100101 Firefox/145.0",
    accept_language=None,
    assessments_from_ip=1,
    webdriver=False,
    features=None,
)
