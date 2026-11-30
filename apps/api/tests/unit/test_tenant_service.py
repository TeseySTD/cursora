import hashlib
from datetime import UTC, datetime

import pytest
from support.sessions import FakeClock
from support.tenant import InMemorySiteRepository

from cursora_api.modules.tenant.service import SiteNotFoundError, TenantService

NOW = datetime(2026, 11, 23, 12, 0, tzinfo=UTC)


@pytest.fixture
def repository() -> InMemorySiteRepository:
    return InMemorySiteRepository()


@pytest.fixture
def service(repository: InMemorySiteRepository) -> TenantService:
    return TenantService(repository, clock=FakeClock(NOW))


async def test_create_site_stores_only_the_secret_hash(
    service: TenantService, repository: InMemorySiteRepository
) -> None:
    site, secret_key = await service.create_site("example.com", ["https://example.com"])

    assert repository.rows == {site.id: site}
    assert site.domain == "example.com"
    assert site.allowed_origins == ["https://example.com"]
    assert site.sensitivity == 50
    assert site.name == "example.com"
    assert site.created_at == NOW
    assert site.secret_key_hash == hashlib.sha256(secret_key.encode()).hexdigest()
    assert secret_key not in vars(site).values()


async def test_every_site_gets_its_own_keys(service: TenantService) -> None:
    sites = [await service.create_site("example.com", []) for _ in range(50)]

    assert len({site.site_key for site, _ in sites}) == 50
    assert len({secret for _, secret in sites}) == 50
    assert not {site.site_key for site, _ in sites} & {secret for _, secret in sites}


async def test_find_by_site_key(service: TenantService) -> None:
    site, _ = await service.create_site("example.com", [])

    assert await service.find_by_site_key(site.site_key) is site
    assert await service.find_by_site_key("unknown") is None


async def test_list_sites_never_exposes_secrets(service: TenantService) -> None:
    site, secret_key = await service.create_site("example.com", [], name="Shop")

    sites = await service.list_sites()

    assert [s.model_dump() for s in sites] == [
        {"id": site.id, "name": "Shop", "site_key": site.site_key, "sensitivity": 50}
    ]
    assert secret_key not in str(sites)
    assert site.secret_key_hash not in str(sites)


async def test_get_site(service: TenantService) -> None:
    site, _ = await service.create_site("example.com", [])

    assert (await service.get_site(site.id)).site_key == site.site_key


async def test_get_unknown_site(service: TenantService) -> None:
    with pytest.raises(SiteNotFoundError):
        await service.get_site(99)


async def test_set_sensitivity(service: TenantService, repository: InMemorySiteRepository) -> None:
    site, _ = await service.create_site("example.com", [])

    updated = await service.set_sensitivity(site.id, 80)

    assert updated.sensitivity == 80
    assert repository.rows[site.id].sensitivity == 80


async def test_set_sensitivity_of_unknown_site(service: TenantService) -> None:
    with pytest.raises(SiteNotFoundError):
        await service.set_sensitivity(99, 80)


async def test_find_by_id(service: TenantService) -> None:
    site, _ = await service.create_site("example.com", [])

    assert await service.find_by_id(site.id) is site
    assert await service.find_by_id(site.id + 1) is None
