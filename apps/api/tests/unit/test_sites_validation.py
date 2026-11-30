"""Request validation of the sites and insights endpoints; rejected before the database is used."""

import pytest
from httpx import AsyncClient


@pytest.mark.parametrize("sensitivity", [-1, 101, "high", None])
async def test_patch_site_validates_sensitivity(client: AsyncClient, sensitivity: object) -> None:
    response = await client.patch("/v1/sites/1", json={"sensitivity": sensitivity})
    assert response.status_code == 422


async def test_patch_site_rejects_other_fields(client: AsyncClient) -> None:
    response = await client.patch("/v1/sites/1", json={"sensitivity": 5, "name": "x"})
    assert response.status_code == 422


@pytest.mark.parametrize("days", [0, -1, 366])
async def test_insights_days_is_bounded(client: AsyncClient, days: int) -> None:
    response = await client.get("/v1/insights/summary", params={"site_id": 1, "days": days})
    assert response.status_code == 422


async def test_insights_summary_needs_a_site(client: AsyncClient) -> None:
    assert (await client.get("/v1/insights/summary")).status_code == 422
