"""Exercise the owner inventory without other tests' participants in the database."""

import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import asyncpg
import pytest
from contracts._base import DEFAULT_OWNER_ID
from db.migrate import apply_migrations
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from storage.timescale import analysis

URL = os.getenv("E2E_DATABASE_URL")
pytestmark = [pytest.mark.e2e, pytest.mark.skipif(not URL, reason="set E2E_DATABASE_URL")]
DB = Path(__file__).resolve().parents[2] / "db"
START = datetime(2020, 4, 1, tzinfo=UTC)
END = START + timedelta(hours=1)


@pytest.fixture
async def home():
    name = f"heart_rate_{uuid4().hex}"
    admin = await asyncpg.connect(URL)
    url = URL.rsplit("/", 1)[0] + "/" + name
    try:
        await admin.execute(f"CREATE DATABASE {name}")
        yield url
    finally:
        await admin.execute(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)")
        await admin.close()


async def _read(url, owner):
    engine = create_async_engine(url.replace("postgresql:", "postgresql+asyncpg:"))
    try:
        async with AsyncSession(engine) as session:
            args = (session, START, END)
            hours = await analysis.fetch_hr_observations(*args, owner_id=owner)
            days = await analysis.fetch_heart_rate_daily_from_hourly(*args, owner_id=owner)
            if not days:
                days = await analysis.fetch_heart_rate_daily_from_raw(*args, owner_id=owner)
            return hours, [(d.value, d.sample_count) for d in days]
    finally:
        await engine.dispose()


async def _save(conn):
    await conn.execute(
        "CALL refresh_continuous_aggregate('hr_hourly', $1::timestamptz, $2::timestamptz)",
        START,
        END,
    )


async def test_last_reading_and_last_chunk_do_not_transfer_a_saved_hour(home):
    await apply_migrations(home, DB / "migrations", baseline=DB / "schema.sql")
    conn = await asyncpg.connect(home)
    guest = uuid4()
    try:
        await conn.execute("INSERT INTO heart_rate (time, bpm) VALUES ($1, 61)", START)
        await _save(conn)
        await conn.execute("SELECT drop_chunks('heart_rate', older_than => now())")
        assert not await conn.fetchval("SELECT count(*) FROM heart_rate")
        assert await _read(home, DEFAULT_OWNER_ID) == ([(START, 61.0)], [(61.0, 1)])
        assert await _read(home, guest) == ([], [])
        await conn.execute(
            "INSERT INTO heart_rate (time, bpm, owner_id) VALUES ($1, 144, $2)", START, guest
        )
        assert await _read(home, guest) == ([(START, 144.0)], [(144.0, 1)])
        await conn.execute("DELETE FROM heart_rate WHERE owner_id = $1", guest)
        assert await _read(home, guest) == ([], [])
        assert await _read(home, DEFAULT_OWNER_ID) == ([], [])
        assert await conn.fetchval("SELECT avg_bpm FROM hr_hourly") == 61
    finally:
        await conn.close()


async def test_upgrade_never_assigns_an_orphan_to_a_later_writer(home, tmp_path):
    for path in (DB / "migrations").glob("*.sql"):
        if path.name < "049":
            (tmp_path / path.name).write_bytes(path.read_bytes())
    await apply_migrations(home, tmp_path, baseline=DB / "schema.sql")
    conn = await asyncpg.connect(home)
    try:
        await conn.execute(
            "INSERT INTO heart_rate (time, bpm, owner_id) VALUES ($1, 144, $2)", START, uuid4()
        )
        await _save(conn)
        await conn.execute("DELETE FROM heart_rate")
        await apply_migrations(home, DB / "migrations")
        await conn.execute("INSERT INTO heart_rate (time, bpm) VALUES ($1, 62)", START)
        assert await _read(home, DEFAULT_OWNER_ID) == ([(START, 62.0)], [(62.0, 1)])
        assert await conn.fetchval("SELECT avg_bpm FROM hr_hourly") == 144
    finally:
        await conn.close()
