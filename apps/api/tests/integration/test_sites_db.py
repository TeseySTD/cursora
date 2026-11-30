"""Sites endpoints against a real PostgreSQL."""

import pytest
from httpx import AsyncClient

from cursora_api.modules.tenant.models import Site

pytestmark = pytest.mark.integration

SITE_FIELDS = {"id", "name", "site_key", "sensitivity"}
UNKNOWN_OFFSET = 1_000_000


async def test_list_contains_the_site_without_secrets(client: AsyncClient, site: Site) -> None:
    response = await client.get("/v1/sites")

    assert response.status_code == 200
    [body] = [s for s in response.json() if s["id"] == site.id]
    assert body == {
        "id": site.id,
        "name": "example.com",
        "site_key": site.site_key,
        "sensitivity": 50,
    }
    assert site.secret_key_hash not in response.text
    assert "secret" not in response.text


async def test_get_site(client: AsyncClient, site: Site) -> None:
    response = await client.get(f"/v1/sites/{site.id}")

    assert response.status_code == 200
    assert set(response.json()) == SITE_FIELDS
    assert response.json()["site_key"] == site.site_key


async def test_get_unknown_site_is_404(client: AsyncClient, site: Site) -> None:
    assert (await client.get(f"/v1/sites/{site.id + UNKNOWN_OFFSET}")).status_code == 404


@pytest.mark.parametrize("sensitivity", [0, 80, 100])
async def test_patch_persists_sensitivity(
    client: AsyncClient, site: Site, sensitivity: int
) -> None:
    response = await client.patch(f"/v1/sites/{site.id}", json={"sensitivity": sensitivity})

    assert response.status_code == 200
    assert set(response.json()) == SITE_FIELDS
    assert response.json()["sensitivity"] == sensitivity
    assert (await client.get(f"/v1/sites/{site.id}")).json()["sensitivity"] == sensitivity


async def test_patch_out_of_range_changes_nothing(client: AsyncClient, site: Site) -> None:
    for sensitivity in (-1, 101):
        response = await client.patch(f"/v1/sites/{site.id}", json={"sensitivity": sensitivity})
        assert response.status_code == 422

    assert (await client.get(f"/v1/sites/{site.id}")).json()["sensitivity"] == 50


async def test_patch_unknown_site_is_404(client: AsyncClient, site: Site) -> None:
    response = await client.patch(f"/v1/sites/{site.id + UNKNOWN_OFFSET}", json={"sensitivity": 10})
    assert response.status_code == 404
