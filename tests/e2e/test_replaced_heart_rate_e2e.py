"""E2E: a heart rate reading that was deleted or replaced on the phone does not count.

``hr_hourly`` counts it still: the aggregate has no status. Trends and the check for
unusual readings read the hours, so they count them again when a reading is switched off.
"""

from __future__ import annotations

import os
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from storage.timescale import analysis

DATABASE_URL = os.getenv("E2E_DATABASE_URL")

pytestmark = [
    pytest.mark.e2e,
    pytest.mark.skipif(not DATABASE_URL, reason="set E2E_DATABASE_URL to run e2e"),
]

START = datetime(2019, 3, 4, tzinfo=UTC)
END = START + timedelta(days=2)
RATES = (60, 63, 190)


@pytest.fixture
async def engine():
    engine = create_async_engine(DATABASE_URL.replace("postgresql:", "postgresql+asyncpg:"))
    try:
        yield engine
    finally:
        await engine.dispose()


async def _refresh(engine) -> None:
    async with engine.connect() as conn:
        await conn.execution_options(isolation_level="AUTOCOMMIT")
        await conn.execute(
            text("CALL refresh_continuous_aggregate('hr_hourly', '2019-03-01', '2019-03-10')")
        )


@pytest.fixture
async def person(engine, monkeypatch):
    """The only person with a heart rate, as in most homes: three readings an hour."""

    async def alone(session, owner_id):
        return True

    monkeypatch.setattr(analysis, "_heart_rate_is_single_owner", alone)
    owner = uuid4()
    async with engine.begin() as conn:
        device = await conn.scalar(
            text("INSERT INTO devices (device_type) VALUES (:name) RETURNING id"),
            {"name": f"e2e watch {owner}"},
        )
        await conn.execute(
            text(
                "INSERT INTO heart_rate (time, device_id, bpm, owner_id) "
                "SELECT CAST(:start AS timestamptz) + hour * interval '1 hour'"
                "       + place * interval '10 minutes', :device, rate, :owner "
                "FROM generate_series(0, 47) AS hour, "
                "     unnest(CAST(:rates AS int[])) WITH ORDINALITY AS r(rate, place)"
            ),
            {"start": START, "device": device, "owner": owner, "rates": list(RATES)},
        )
    await _refresh(engine)
    try:
        yield owner
    finally:
        async with engine.begin() as conn:
            await conn.execute(text("DELETE FROM heart_rate WHERE owner_id = :o"), {"o": owner})
        await _refresh(engine)


async def _read(engine, owner):
    async with AsyncSession(engine) as session:
        hours = await analysis.fetch_hr_observations(session, START, END, owner_id=owner)
        days = await analysis.fetch_heart_rate_daily_from_hourly(
            session, START, END, owner_id=owner
        )
    return hours, [(row.day, row.value, int(row.sample_count)) for row in days]


async def test_a_deleted_reading_leaves_the_hours_and_the_days(engine, person):
    hours, days = await _read(engine, person)
    assert {value for _, value in hours} == {104.0}
    assert [day[1:] for day in days] == [(104.0, 72), (104.0, 72)]

    async with engine.begin() as conn:
        await conn.execute(
            text("UPDATE heart_rate SET status = 'superseded' WHERE owner_id = :o AND bpm = 190"),
            {"o": person},
        )
    await _refresh(engine)

    hours, days = await _read(engine, person)
    assert [bucket for bucket, _ in hours] == [START + timedelta(hours=n) for n in range(48)]
    assert {value for _, value in hours} == {62.0}
    assert days == [
        (START.date(), 62.0, 48),
        ((START + timedelta(days=1)).date(), 62.0, 48),
    ]


async def test_a_home_without_such_readings_keeps_its_answer(engine, person, monkeypatch):
    before = await _read(engine, person)
    monkeypatch.setattr(analysis, "_HOURS_WITHOUT_REPLACED", "nothing_there")
    assert await _read(engine, person) == before
