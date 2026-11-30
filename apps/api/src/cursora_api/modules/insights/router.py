"""HTTP layer of the insights module: request/response mapping only, no business logic."""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, status

from cursora_api.core.db import SessionDep
from cursora_api.modules.insights.schemas import SummaryResponse
from cursora_api.modules.insights.service import InsightsService
from cursora_api.modules.tenant.service import SiteNotFoundError

router = APIRouter(prefix="/insights", tags=["insights"])

# One year: keeps the zero-filled daily list bounded.
MAX_DAYS = 365


def get_insights_service(db: SessionDep) -> InsightsService:
    return InsightsService.for_db(db)


InsightsServiceDep = Annotated[InsightsService, Depends(get_insights_service)]

NOT_FOUND: dict[int | str, dict[str, Any]] = {
    status.HTTP_404_NOT_FOUND: {"description": "No site has this id."}
}


@router.get("/summary", responses=NOT_FOUND)
async def summary(
    service: InsightsServiceDep, site_id: int, days: Annotated[int, Query(ge=1, le=MAX_DAYS)] = 7
) -> SummaryResponse:
    """Assessment counts of a site over the last ``days`` UTC days, today included.

    One row per assessment of every stage; days without assessments are zeros.
    """
    try:
        return await service.summary(site_id, days)
    except SiteNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Site not found") from None
