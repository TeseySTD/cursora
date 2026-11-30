"""Register a site for local development and print its keys.

There is no admin API for sites yet; this stands in for it. The secret key is printed once and
only its hash is stored, so copy it now.

Usage:
    pnpm api:create-site --domain localhost --origin http://localhost:5174
    pnpm api:seed          # the demo site of the MVP, safe to run again
"""

import argparse
import asyncio

from cursora_api.core.config import get_settings
from cursora_api.core.db import create_engine, create_sessionmaker
from cursora_api.modules.risk.sensitivity import SENSITIVITY_DEFAULT
from cursora_api.modules.tenant.service import TenantService

DEMO_NAME = "Demo shop"
DEMO_SITE_KEY = "demo-site-key"
DEMO_DOMAIN = "localhost"
# The customer Nginx of the demo and the widget dev harness. Origins are not enforced in the MVP.
DEMO_ORIGINS = ["http://localhost:8081", "http://localhost:5174"]


async def create_site(
    domain: str,
    origins: list[str],
    *,
    name: str | None = None,
    site_key: str | None = None,
    sensitivity: int = SENSITIVITY_DEFAULT,
    skip_existing: bool = False,
) -> None:
    engine = create_engine(get_settings())
    try:
        async with create_sessionmaker(engine)() as db:
            service = TenantService.for_db(db)
            if skip_existing and site_key and await service.find_by_site_key(site_key):
                print(f"site key:   {site_key} (already exists, nothing changed)")
                return
            site, secret_key = await service.create_site(
                domain, origins, name=name, site_key=site_key, sensitivity=sensitivity
            )
    finally:
        await engine.dispose()
    print(f"site key:   {site.site_key}")
    print(f"secret key: {secret_key}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Register a site for local development.")
    parser.add_argument("--domain", help="the site's domain, e.g. example.com")
    parser.add_argument("--name", help="display name; defaults to the domain")
    parser.add_argument("--site-key", help="fixed site key instead of a random one")
    parser.add_argument(
        "--sensitivity", type=int, default=SENSITIVITY_DEFAULT, help="0-100, default 50"
    )
    parser.add_argument(
        "--origin",
        action="append",
        default=[],
        dest="origins",
        help="an allowed request origin, e.g. https://example.com (repeatable)",
    )
    parser.add_argument(
        "--demo",
        action="store_true",
        help="register the MVP demo site (idempotent); other site options are ignored",
    )
    args = parser.parse_args()
    if args.demo:
        asyncio.run(
            create_site(
                DEMO_DOMAIN,
                DEMO_ORIGINS,
                name=DEMO_NAME,
                site_key=DEMO_SITE_KEY,
                sensitivity=SENSITIVITY_DEFAULT,
                skip_existing=True,
            )
        )
        return
    if not args.domain:
        parser.error("--domain is required unless --demo is given")
    asyncio.run(
        create_site(
            args.domain,
            args.origins,
            name=args.name,
            site_key=args.site_key,
            sensitivity=args.sensitivity,
        )
    )


if __name__ == "__main__":
    main()
