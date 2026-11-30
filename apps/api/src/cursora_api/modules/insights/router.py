"""HTTP layer of the insights module: request/response mapping only, no business logic."""

from typing import Annotated

from fastapi import APIRouter, Depends, Query

from cursora_api.modules.insights.schemas import SummaryResponse
from cursora_api.modules.insights.service import InsightsService

router = APIRouter(prefix="/insights", tags=["insights"])


def get_insights_service() -> InsightsService:
    return InsightsService()


InsightsServiceDep = Annotated[InsightsService, Depends(get_insights_service)]


@router.get("/summary")
async def summary(
    service: InsightsServiceDep, site_id: int, days: Annotated[int, Query(ge=1)] = 7
) -> SummaryResponse:
    """Assessment counts of a site over the last ``days`` days.

    STUB: fixed numbers in the final shape.
    """
    return await service.summary(site_id, days)
