"""HTTP layer of the risk module: request/response mapping only, no business logic."""

from datetime import timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status

from cursora_api.core.client_ip import client_ip, hash_ip
from cursora_api.core.config import Settings, SettingsDep
from cursora_api.core.db import SessionDep
from cursora_api.modules.risk.decision import AssessmentStage
from cursora_api.modules.risk.ml_port import MlScorer
from cursora_api.modules.risk.ml_sklearn import NullScorer
from cursora_api.modules.risk.repository import DecisionRepository
from cursora_api.modules.risk.schemas import AssessRequest, AssessResponse
from cursora_api.modules.risk.service import AssessmentService, RequestSignals
from cursora_api.modules.sessions.cookie import SessionCookie, set_session_cookie
from cursora_api.modules.sessions.service import SessionInvalidError, SessionService
from cursora_api.modules.tenant.service import TenantService

router = APIRouter(prefix="/risk", tags=["risk"])


def get_ml_scorer(request: Request) -> MlScorer:
    """FastAPI dependency: the scorer loaded at startup; override it in tests."""
    scorer: MlScorer = getattr(request.app.state, "ml_scorer", None) or NullScorer()
    return scorer


def get_assessment_service(
    db: SessionDep, settings: SettingsDep, scorer: Annotated[MlScorer, Depends(get_ml_scorer)]
) -> AssessmentService:
    return AssessmentService(
        DecisionRepository(db),
        SessionService.for_db(db, ttl=timedelta(seconds=settings.session_ttl_s)),
        TenantService.for_db(db),
        scorer,
    )


AssessmentServiceDep = Annotated[AssessmentService, Depends(get_assessment_service)]


def request_signals(request: Request, settings: Settings) -> RequestSignals:
    """What an assessment takes from the request: the client IP (and its keyed hash), the
    User-Agent and the Accept-Language. Shared with routers that assess after their own check."""
    ip = client_ip(request)
    return RequestSignals(
        client_ip=ip,
        ip_hash=None if ip is None else hash_ip(ip, settings.hmac_secret.get_secret_value()),
        user_agent=request.headers.get("user-agent"),
        accept_language=request.headers.get("accept-language"),
    )


@router.post(
    "/assess",
    responses={
        status.HTTP_401_UNAUTHORIZED: {
            "description": "No session cookie, or its session is unknown or expired. Nothing is "
            "assessed; open a new session instead."
        },
    },
)
async def assess(
    body: AssessRequest,
    request: Request,
    response: Response,
    service: AssessmentServiceDep,
    settings: SettingsDep,
    session_id: SessionCookie = None,
) -> AssessResponse:
    """Assess the visitor's session and move it to the state that follows from the decision.

    ``initial`` runs a few seconds after the widget loads, ``checkbox`` when the visitor ticks
    the checkbox (with the buffered signals). ``allow`` makes the session ``verified``,
    ``challenge`` ``challenge_required`` and ``block`` ``blocked`` for 10 minutes, with the
    cookie set again to expire with the block. A ``verified`` or ``blocked`` session is answered
    from its state.
    """
    try:
        outcome = await service.assess(
            session_id,
            AssessmentStage(body.stage),
            [signal.model_dump(mode="json") for signal in body.signals or []],
            request_signals(request, settings),
        )
    except SessionInvalidError:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "No live session") from None
    if outcome.expiry_changed:
        set_session_cookie(response, outcome.session, settings)
    return AssessResponse(decision=outcome.decision, state=outcome.session.state)
