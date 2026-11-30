"""HTTP layer of the gate module: request/response mapping only, no business logic."""

from datetime import timedelta
from typing import Annotated

from fastapi import APIRouter, Cookie, Depends, Header, Response, status

from cursora_api.core.config import SettingsDep
from cursora_api.core.db import SessionDep
from cursora_api.modules.gate.schemas import GateVerdict
from cursora_api.modules.gate.service import GateService
from cursora_api.modules.sessions.service import SessionService
from cursora_api.modules.tenant.service import TenantService

router = APIRouter(prefix="/gate", tags=["gate"])

# Same names as the sessions module and the widget; Nginx forwards the cookie and sets the header.
SESSION_COOKIE = "cursora_session"
SITE_KEY_HEADER = "X-Cursora-Site-Key"


def get_gate_service(db: SessionDep, settings: SettingsDep) -> GateService:
    sessions = SessionService.for_db(db, ttl=timedelta(seconds=settings.session_ttl_s))
    return GateService(sessions, TenantService.for_db(db))


GateServiceDep = Annotated[GateService, Depends(get_gate_service)]

_STATUS = {
    GateVerdict.PASS: status.HTTP_204_NO_CONTENT,
    GateVerdict.UNVERIFIED: status.HTTP_401_UNAUTHORIZED,
    GateVerdict.BLOCKED: status.HTTP_403_FORBIDDEN,
}


@router.get(
    "/check",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    responses={
        status.HTTP_401_UNAUTHORIZED: {
            "description": "No live verified session: missing, expired, unknown, of another "
            "site, `new` or `challenge_required`. Nginx redirects to the challenge page."
        },
        status.HTTP_403_FORBIDDEN: {
            "description": "The session is `blocked`. Nginx serves the blocked page."
        },
    },
)
async def check(
    service: GateServiceDep,
    session_id: Annotated[str | None, Cookie(alias=SESSION_COOKIE)] = None,
    site_key: Annotated[str | None, Header(alias=SITE_KEY_HEADER)] = None,
) -> Response:
    """Nginx ``auth_request`` target for protected routes.

    Nginx treats 2xx as "let the request through" and 401/403 as "deny". The response has no
    body: Nginx's ``error_page`` decides what the visitor sees.
    """
    verdict = await service.check(session_id, site_key)
    return Response(status_code=_STATUS[verdict])
