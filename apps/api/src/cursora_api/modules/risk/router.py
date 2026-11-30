"""HTTP layer of the risk module: request/response mapping only, no business logic."""

from typing import Annotated

from fastapi import APIRouter, Depends, status

from cursora_api.modules.risk.schemas import AssessRequest, AssessResponse
from cursora_api.modules.risk.service import AssessmentService

router = APIRouter(prefix="/risk", tags=["risk"])


def get_assessment_service() -> AssessmentService:
    return AssessmentService()


AssessmentServiceDep = Annotated[AssessmentService, Depends(get_assessment_service)]


@router.post(
    "/assess",
    responses={status.HTTP_401_UNAUTHORIZED: {"description": "No live session cookie."}},
)
async def assess(body: AssessRequest, service: AssessmentServiceDep) -> AssessResponse:
    """Assess the visitor's session and move it to the state that follows from the decision.

    STUB: always answers ``allow`` / ``verified`` until the Risk Engine is wired in.
    """
    return await service.assess(body)
