"""E2E: every run of the migrate command turns TimescaleDB's usage reports off.

The setting is kept per database, so it is lost when a backup goes into a new one: that is
why it is not a numbered migration. Each test makes a database of its own on the e2e server.
"""

from __future__ import annotations

import os
from pathlib import Path
from urllib.parse import quote, urlsplit

import pytest

DATABASE_URL = os.getenv("E2E_DATABASE_URL")

pytestmark = [
    pytest.mark.e2e,
    pytest.mark.skipif(not DATABASE_URL, reason="set E2E_DATABASE_URL to run e2e"),
]

NAME = "Quiet home's data"
GUEST = "quiet_guest"


def _url(database: str, user: str | None = None) -> str:
    url = urlsplit(DATABASE_URL or "")
    login = f"{user}:{user}" if user else url.netloc.rpartition("@")[0]
    return f"postgresql://{login}@{url.netloc.rpartition('@')[2]}/{quote(database, safe='')}"


async def _ask(database: str, *statements: str):
    import asyncpg

    conn = await asyncpg.connect(_url(database))
    try:
        for statement in statements[:-1]:
            await conn.execute(statement)
        return await conn.fetchval(statements[-1])
    finally:
        await conn.close()


async def _level(database: str) -> str:
    return await _ask(database, "SELECT current_setting('timescaledb.telemetry_level', true)")


async def _drop() -> None:
    await _ask("postgres", f'DROP DATABASE IF EXISTS "{NAME}" WITH (FORCE)', "SELECT 1")
    await _ask("postgres", f"DROP ROLE IF EXISTS {GUEST}", "SELECT 1")


async def _new_database(level: str = "basic") -> None:
    await _ask("postgres", f'DROP DATABASE IF EXISTS "{NAME}" WITH (FORCE)', "SELECT 1")
    await _ask("postgres", f'CREATE DATABASE "{NAME}"', "SELECT 1")
    await _ask(
        NAME,
        "CREATE EXTENSION IF NOT EXISTS timescaledb",
        f"ALTER DATABASE \"{NAME}\" SET timescaledb.telemetry_level = '{level}'",
        "SELECT 1",
    )


@pytest.fixture
async def database():
    await _drop()
    await _new_database()
    yield NAME
    await _drop()


@pytest.mark.asyncio
async def test_every_database_with_the_extension_is_quiet(database: str, tmp_path: Path) -> None:
    from db.migrate import apply_migrations

    has_it = "SELECT count(*) FROM pg_extension WHERE extname = 'timescaledb'"
    others = ["postgres"] if await _ask("postgres", has_it) else []
    for name in others:
        await _ask(name, f"ALTER DATABASE {name} SET timescaledb.telemetry_level = 'basic'", has_it)
    assert await _level(database) == "basic"

    result = await apply_migrations(_url(database), tmp_path)

    assert result.usage_reports_on == []
    assert {name: await _level(name) for name in [database, *others]} == dict.fromkeys(
        [database, *others], "off"
    )


@pytest.mark.asyncio
async def test_a_database_made_again_is_quiet_after_the_next_run(
    database: str, tmp_path: Path
) -> None:
    from db.migrate import apply_migrations

    await apply_migrations(_url(database), tmp_path)
    await _new_database()
    assert await _level(database) == "basic"
    await apply_migrations(_url(database), tmp_path)
    assert await _level(database) == "off"


@pytest.mark.asyncio
async def test_without_the_right_it_says_so_and_a_later_run_with_it_works(
    database: str, tmp_path: Path
) -> None:
    from db.migrate import apply_migrations

    (tmp_path / "001_new.sql").write_text("CREATE TABLE quiet_new (id int);")
    await _ask(
        database,
        f"CREATE ROLE {GUEST} LOGIN PASSWORD '{GUEST}'",
        f"GRANT CREATE ON SCHEMA public TO {GUEST}",
        "SELECT 1",
    )

    result = await apply_migrations(_url(database, GUEST), tmp_path)
    assert result.applied == ["001_new.sql"]
    assert database in result.usage_reports_on
    assert await _level(database) == "basic"

    await _ask(
        database,
        f"REASSIGN OWNED BY {GUEST} TO CURRENT_USER",
        f"DROP OWNED BY {GUEST}",
        "SELECT 1",
    )
    result = await apply_migrations(_url(database), tmp_path)
    assert result.usage_reports_on == []
    assert await _level(database) == "off"


@pytest.mark.asyncio
async def test_a_database_without_the_extension_is_left_alone(
    database: str, tmp_path: Path
) -> None:
    from db.migrate import apply_migrations

    await _ask(database, "DROP EXTENSION timescaledb", "SELECT 1")
    result = await apply_migrations(_url(database), tmp_path)
    assert result.usage_reports_on == []
