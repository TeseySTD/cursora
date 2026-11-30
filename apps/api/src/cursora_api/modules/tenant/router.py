"""HTTP layer of the tenant module: request/response mapping only, no business logic."""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, status

from cursora_api.core.db import SessionDep
from cursora_api.modules.tenant.schemas import SiteResponse, SiteUpdate
from cursora_api.modules.tenant.service import TenantService

router = APIRouter(prefix="/sites", tags=["tenant"])


def get_tenant_service(db: SessionDep) -> TenantService:
    return TenantService.for_db(db)


TenantServiceDep = Annotated[TenantService, Depends(get_tenant_service)]

NOT_FOUND: dict[int | str, dict[str, Any]] = {
    status.HTTP_404_NOT_FOUND: {"description": "No site has this id."}
}


@router.get("")
async def list_sites(service: TenantServiceDep) -> list[SiteResponse]:
    """The sites the admin manages. STUB: one fixed demo site."""
    return await service.list_sites()


@router.get("/{site_id}", responses=NOT_FOUND)
async def get_site(site_id: int, service: TenantServiceDep) -> SiteResponse:
    """One site. STUB: a fixed demo site under the requested id."""
    return await service.get_site(site_id)


@router.patch("/{site_id}", responses=NOT_FOUND)
async def update_site(site_id: int, body: SiteUpdate, service: TenantServiceDep) -> SiteResponse:
    """Change a site's sensitivity. STUB: echoes the new value, nothing is stored."""
    return await service.set_sensitivity(site_id, body.sensitivity)
