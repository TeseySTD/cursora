"""The MVP contract migration, upgraded and downgraded on a scratch database.

A separate database keeps the shared one (and its other tests) untouched.
"""

import os
import subprocess
import sys
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from cursora_api.core.config import Settings

pytestmark = pytest.mark.integration

ALEMBIC_INI = Path(__file__).resolve().parents[2] / "alembic.ini"
BEFORE = "98f5239bcdab"
SCRATCH_DB = "cursora_migration_test"


@pytest.fixture
async def scratch(settings: Settings) -> AsyncIterator[tuple[str, AsyncEngine]]:
    url = make_url(settings.database_url)
    admin = create_async_engine(url, isolation_level="AUTOCOMMIT")
    async with admin.connect() as conn:
        await conn.execute(text(f"DROP DATABASE IF EXISTS {SCRATCH_DB} WITH (FORCE)"))
        await conn.execute(text(f"CREATE DATABASE {SCRATCH_DB}"))
    scratch_url = url.set(database=SCRATCH_DB)
    engine = create_async_engine(scratch_url)
    yield scratch_url.render_as_string(hide_password=False), engine
    await engine.dispose()
    async with admin.connect() as conn:
        await conn.execute(text(f"DROP DATABASE IF EXISTS {SCRATCH_DB} WITH (FORCE)"))
    await admin.dispose()


def alembic(url: str, *args: str) -> None:
    env = {**os.environ, "CURSORA_DATABASE_URL": url}
    subprocess.run(
        [sys.executable, "-m", "alembic", "-c", str(ALEMBIC_INI), *args],
        check=True,
        env=env,
        capture_output=True,
        text=True,
    )


async def columns(engine: AsyncEngine, table: str) -> set[str]:
    async with engine.connect() as conn:
        result = await conn.execute(
            text("SELECT column_name FROM information_schema.columns WHERE table_name = :t"),
            {"t": table},
        )
        return {row[0] for row in result}


async def test_upgrade_backfills_and_downgrade_round_trips(
    scratch: tuple[str, AsyncEngine],
) -> None:
    url, engine = scratch
    alembic(url, "upgrade", BEFORE)
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO sites (site_key, secret_key_hash, domain, allowed_origins,"
                " sensitivity, created_at) VALUES ('k', 'h', 'old.example', '{}', NULL, now())"
            )
        )
        await conn.execute(
            text(
                "INSERT INTO decisions (session_id, site_id, decision, score, sensitivity,"
                " created_at) VALUES ('s', (SELECT id FROM sites), 'allow', 0, 0, now())"
            )
        )

    alembic(url, "upgrade", "head")
    async with engine.connect() as conn:
        site = (await conn.execute(text("SELECT name, sensitivity FROM sites"))).one()
        decision = (await conn.execute(text("SELECT stage, reasons FROM decisions"))).one()
        default = await conn.scalar(
            text(
                "SELECT column_default FROM information_schema.columns"
                " WHERE table_name = 'sites' AND column_name = 'sensitivity'"
            )
        )
    assert tuple(site) == ("old.example", 50)
    assert tuple(decision) == ("initial", [])
    assert default is not None
    assert default.startswith("'50'") or default == "50"
    assert {"failed_attempts", "verified_at", "ip_hash", "user_agent"} <= await columns(
        engine, "widget_sessions"
    )
    assert {"id", "session_id", "route", "issued_at", "expires_at", "status"} == await columns(
        engine, "challenges"
    )

    alembic(url, "downgrade", BEFORE)
    assert await columns(engine, "challenges") == set()
    assert not {"failed_attempts", "verified_at", "ip_hash", "user_agent"} & await columns(
        engine, "widget_sessions"
    )
    assert not {"stage", "reasons"} & await columns(engine, "decisions")
    assert "name" not in await columns(engine, "sites")

    alembic(url, "upgrade", "head")
