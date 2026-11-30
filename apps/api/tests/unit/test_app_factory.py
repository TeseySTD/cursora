from fastapi import FastAPI

from cursora_api.core.config import Settings
from cursora_api.main import create_app

MODULES = {"tenant", "sessions", "risk", "challenges", "gate", "insights"}


def test_create_app_returns_configured_app(settings: Settings) -> None:
    app = create_app(settings)
    assert isinstance(app, FastAPI)
    assert app.state.settings is settings
    assert {
        "/health",
        "/health/db",
        "/v1/gate/check",
        "/v1/sessions",
        "/v1/sessions/signals",
        "/v1/risk/assess",
        "/v1/challenges",
        "/v1/challenges/{challenge_id}/answer",
        "/v1/sites",
        "/v1/sites/{site_id}",
        "/v1/insights/summary",
    } <= set(app.openapi()["paths"])


def test_every_module_is_documented(app: FastAPI) -> None:
    tags = {tag["name"] for tag in app.openapi()["tags"]}
    assert tags >= MODULES


def test_operation_ids_are_stable(app: FastAPI) -> None:
    ids = {op["operationId"] for path in app.openapi()["paths"].values() for op in path.values()}
    assert ids == {
        "system_health",
        "system_health_db",
        "gate_check",
        "sessions_ensure_session",
        "sessions_ingest_signals",
        "risk_assess",
        "challenges_issue_challenge",
        "challenges_answer_challenge",
        "tenant_list_sites",
        "tenant_get_site",
        "tenant_update_site",
        "insights_summary",
    }
