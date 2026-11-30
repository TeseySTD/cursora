"""HTTP layer of the challenges module: request/response mapping only, no business logic."""

from datetime import timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status

from cursora_api.core.config import SettingsDep
from cursora_api.core.db import SessionDep
from cursora_api.modules.challenges.repository import ChallengeRepository
from cursora_api.modules.challenges.route import (
    CANVAS_HEIGHT,
    CANVAS_WIDTH,
    TOLERANCE,
    Sample,
)
from cursora_api.modules.challenges.schemas import (
    AnswerRequest,
    AnswerResponse,
    ChallengeResponse,
)
from cursora_api.modules.challenges.service import (
    ChallengeNotAnswerableError,
    ChallengeNotFoundError,
    ChallengeService,
    NotChallengeableError,
)
from cursora_api.modules.risk.router import AssessmentServiceDep, request_signals
from cursora_api.modules.sessions.cookie import SessionCookie, set_session_cookie
from cursora_api.modules.sessions.service import SessionInvalidError, SessionService

router = APIRouter(prefix="/challenges", tags=["challenges"])


def get_challenge_service(
    db: SessionDep, settings: SettingsDep, assessments: AssessmentServiceDep
) -> ChallengeService:
    sessions = SessionService.for_db(db, ttl=timedelta(seconds=settings.session_ttl_s))
    return ChallengeService(ChallengeRepository(db), sessions, assessments)


ChallengeServiceDep = Annotated[ChallengeService, Depends(get_challenge_service)]

NO_SESSION: dict[int | str, dict[str, Any]] = {
    status.HTTP_401_UNAUTHORIZED: {
        "description": "No session cookie, or its session is unknown or expired."
    }
}


@router.post(
    "",
    responses={
        **NO_SESSION,
        status.HTTP_409_CONFLICT: {"description": "The session is not in `challenge_required`."},
    },
)
async def issue_challenge(
    service: ChallengeServiceDep, session_id: SessionCookie = None
) -> ChallengeResponse:
    """Issue a route CAPTCHA to a session that has to solve one.

    The route is random and valid for two minutes. A session has one pending challenge: issuing
    a new one fails the previous.
    """
    try:
        challenge = await service.issue(session_id)
    except SessionInvalidError:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "No live session") from None
    except NotChallengeableError:
        raise HTTPException(status.HTTP_409_CONFLICT, "No challenge to solve") from None
    return ChallengeResponse(
        id=challenge.id,
        width=CANVAS_WIDTH,
        height=CANVAS_HEIGHT,
        tolerance=TOLERANCE,
        route=challenge.route,
    )


@router.post(
    "/{challenge_id}/answer",
    responses={
        **NO_SESSION,
        status.HTTP_404_NOT_FOUND: {"description": "No challenge has this id."},
        status.HTTP_409_CONFLICT: {
            "description": "The challenge is not pending, has expired or belongs to another "
            "session, or the session is not in `challenge_required`."
        },
    },
)
async def answer_challenge(
    challenge_id: int,
    body: AnswerRequest,
    request: Request,
    response: Response,
    service: ChallengeServiceDep,
    settings: SettingsDep,
    session_id: SessionCookie = None,
) -> AnswerResponse:
    """Check the pointer trajectory the visitor drew along the route.

    A trajectory that does not follow the route is a failed attempt; the third blocks the
    session for 10 minutes, with the cookie set again to expire with the block. One that does is
    assessed by the Risk Engine, and its decision moves the session.
    """
    trajectory = [Sample(point.t, point.x, point.y) for point in body.trajectory]
    try:
        outcome = await service.answer(
            session_id, challenge_id, trajectory, request_signals(request, settings)
        )
    except SessionInvalidError:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "No live session") from None
    except ChallengeNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Challenge not found") from None
    except ChallengeNotAnswerableError:
        raise HTTPException(status.HTTP_409_CONFLICT, "Challenge cannot be answered") from None
    if outcome.expiry_changed:
        set_session_cookie(response, outcome.session, settings)
    return AnswerResponse(
        decision=outcome.decision,
        state=outcome.session.state,
        attempts_left=outcome.attempts_left,
    )
