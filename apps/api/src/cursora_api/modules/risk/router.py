"""HTTP layer of the risk module: request/response mapping only, no business logic."""

from datetime import timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status

from cursora_api.core.client_ip import client_ip
from cursora_api.core.config import SettingsDep
from cursora_api.core.db import SessionDep
from cursora_api.modules.risk.repository import DecisionRepository
from cursora_api.modules.risk.rules import RateLimits
from cursora_api.modules.risk.schemas import DecisionResponse
from cursora_api.modules.risk.service import RateWindows, RequestSignals, RiskService
from cursora_api.modules.sessions.cookie import SessionCookie, set_session_cookie
from cursora_api.modules.sessions.service import SessionInvalidError, SessionService
from cursora_api.modules.tenant.service import TenantService

router = APIRouter(prefix="/risk", tags=["risk"])


def get_risk_service(db: SessionDep, settings: SettingsDep) -> RiskService:
    return RiskService(
        DecisionRepository(db),
        SessionService.for_db(db, ttl=timedelta(seconds=settings.session_ttl_s)),
        TenantService.for_db(db),
        limits=RateLimits(
            ip_sessions_max=settings.risk_ip_sessions_max,
            network_sessions_max=settings.risk_network_sessions_max,
        ),
        windows=RateWindows(
            ip=timedelta(seconds=settings.risk_ip_window_s),
            network=timedelta(seconds=settings.risk_network_window_s),
        ),
    )


RiskServiceDep = Annotated[RiskService, Depends(get_risk_service)]


@router.post(
    "/decision",
    responses={
        status.HTTP_401_UNAUTHORIZED: {
            "description": "No session cookie, or its session is unknown or expired. Nothing is "
            "assessed; open a new session instead."
        },
    },
)
async def request_decision(
    request: Request,
    response: Response,
    service: RiskServiceDep,
    settings: SettingsDep,
    session_id: SessionCookie = None,
) -> DecisionResponse:
    """The Risk Engine's decision on the visitor's session: ``allow``, ``challenge`` or ``block``.

    Called by the widget, with the session cookie and no body, once it has opened a new session
    and sent its signals. A ``new`` or ``challenge_required`` session is assessed and its state
    follows the decision (``verified``, ``challenge_required``, ``blocked`` for 15 minutes); a
    ``verified`` or ``blocked`` session is answered from its state. When a block moves the
    session's expiry, the cookie is set again to expire with it.
    """
    signals = RequestSignals(
        client_ip=client_ip(request),
        user_agent=request.headers.get("user-agent"),
        # Names only; Starlette gives them in lower case.
        header_names=frozenset(request.headers.keys()),
    )
    try:
        outcome = await service.decide(session_id, signals)
    except SessionInvalidError:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "No live session") from None
    if outcome.expiry_changed:
        set_session_cookie(response, outcome.session, settings)
    return DecisionResponse(
        decision=outcome.decision,
        state=outcome.session.state,
        expires_at=outcome.session.expires_at,
    )
