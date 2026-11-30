"""HTTP layer of the challenges module: request/response mapping only, no business logic."""

from typing import Annotated

from fastapi import APIRouter, Depends, status

from cursora_api.modules.challenges.schemas import (
    AnswerRequest,
    AnswerResponse,
    ChallengeResponse,
)
from cursora_api.modules.challenges.service import ChallengeService

router = APIRouter(prefix="/challenges", tags=["challenges"])


def get_challenge_service() -> ChallengeService:
    return ChallengeService()


ChallengeServiceDep = Annotated[ChallengeService, Depends(get_challenge_service)]


@router.post(
    "",
    responses={
        status.HTTP_401_UNAUTHORIZED: {"description": "No live session cookie."},
        status.HTTP_409_CONFLICT: {"description": "The session is not in `challenge_required`."},
    },
)
async def issue_challenge(service: ChallengeServiceDep) -> ChallengeResponse:
    """Issue a route CAPTCHA to a session that has to solve one.

    STUB: always returns the same fixed route.
    """
    return await service.issue()


@router.post(
    "/{challenge_id}/answer",
    responses={
        status.HTTP_401_UNAUTHORIZED: {"description": "No live session cookie."},
        status.HTTP_404_NOT_FOUND: {"description": "No such challenge for this session."},
    },
)
async def answer_challenge(
    challenge_id: int, body: AnswerRequest, service: ChallengeServiceDep
) -> AnswerResponse:
    """Check the pointer trajectory the visitor drew along the route.

    STUB: always passes.
    """
    return await service.answer(challenge_id, body)
