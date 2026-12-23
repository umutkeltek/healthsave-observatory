"""The first days after a time zone is saved, on real Postgres.

Before v1.7.0 a server without a saved time zone cut every day in UTC. These
tests send readings the way a phone does, read the days in UTC, save the
person's zone and read again: every reading is in exactly one day, no day is
missing or there twice, and a day total stays on the date the phone gave it.

Every test uses a fresh participant, so the stack's own time zone and data stay
as they are. Skipped unless ``E2E_BASE_URL`` + ``E2E_DATABASE_URL`` are set
(``make e2e``).
"""

from __future__ import annotations

import hashlib
import os
import secrets
from datetime import UTC, date, datetime, timedelta
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import asyncpg
import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from storage.timescale.analysis import fetch_canonical_coverage, fetch_metric_daily_series
from storage.timescale.homeassistant import TimescaleHealthSnapshotRepository
from storage.timescale.year import TimescaleYearRepository

BASE_URL = os.getenv("E2E_BASE_URL")
DATABASE_URL = os.getenv("E2E_DATABASE_URL")
API_KEY = os.getenv("E2E_API_KEY", "")

pytestmark = [
    pytest.mark.e2e,
    pytest.mark.skipif(
        not BASE_URL or not DATABASE_URL,
        reason="set E2E_BASE_URL + E2E_DATABASE_URL to run e2e (see `make e2e`)",
    ),
]

ZONES = ("America/Los_Angeles", "Europe/Istanbul", "Asia/Kolkata")
HALF_HOUR = timedelta(minutes=30)
DAYS = 5
WATCH = "Own midnight E2E Watch"
PHONE_TOTAL = "HealthKit Statistics"
PHONE_SOURCE = "apple-health-healthsave"


class _Person:
    def __init__(self) -> None:
        self.owner: UUID = uuid4()
        self.key = secrets.token_hex(24)

    async def _execute(self, sql: str, *args) -> None:
        conn = await asyncpg.connect(DATABASE_URL)
        try:
            await conn.execute(sql, *args)
        finally:
            await conn.close()

    async def add(self) -> None:
        await self._execute(
            "INSERT INTO api_keys (key_hash, label, scope, owner_id) VALUES ($1, $2, 'ingest', $3)",
            hashlib.sha256(self.key.encode()).hexdigest(),
            f"e2e-midnight-{self.owner.hex[:8]}",
            self.owner,
        )

    async def leave(self) -> None:
        await self._execute(
            "UPDATE api_keys SET revoked_at = NOW() WHERE owner_id = $1", self.owner
        )

    async def save_zone(self, zone: str, boundary: int = 0) -> None:
        await self._execute(
            "INSERT INTO observatory_settings (owner_id, time_zone, day_boundary_minutes) "
            "VALUES ($1, $2, $3) ON CONFLICT (owner_id) DO UPDATE SET "
            "time_zone = EXCLUDED.time_zone, day_boundary_minutes = EXCLUDED.day_boundary_minutes",
            self.owner,
            zone,
            boundary,
        )

    async def send(self, metric: str, readings: list[tuple[datetime, float]], source: str) -> None:
        samples = [
            {
                "date": at.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "qty": qty,
                "source": source,
            }
            for at, qty in readings
        ]
        async with httpx.AsyncClient(base_url=BASE_URL, timeout=60) as client:
            response = await client.post(
                "/api/apple/batch",
                json={"metric": metric, "batch_index": 0, "total_batches": 1, "samples": samples},
                headers={"X-API-Key": self.key},
            )
        assert response.status_code == 200, response.text[:300]

    async def send_watch_day(self, metric: str, start: datetime, end: datetime, qty: float) -> None:
        """A value a watch gives once a day: from the day's midnight to its last reading."""
        sample = {
            "uuid": str(uuid4()).upper(),
            "startDate": f"{start.astimezone(UTC):%Y-%m-%dT%H:%M:%S}.000Z",
            "endDate": f"{end.astimezone(UTC):%Y-%m-%dT%H:%M:%S}.000Z",
            "date": f"{start.astimezone(UTC):%Y-%m-%dT%H:%M:%S}.000Z",
            "qty": qty,
            "unit": "count/min",
            "tzOffsetMinutes": int(start.utcoffset().total_seconds() // 60),
            "source": WATCH,
        }
        async with httpx.AsyncClient(base_url=BASE_URL, timeout=60) as client:
            response = await client.post(
                "/api/apple/batch",
                json={
                    "schema_version": 2,
                    "metric": metric,
                    "batch_index": 0,
                    "total_batches": 1,
                    "samples": [sample],
                    "deletions": [],
                    "source_bundle_id": "com.healthsave.ios",
                    "device": {"name": "iPhone", "model": "iPhone17,2"},
                },
                headers={"X-API-Key": self.key},
            )
        assert response.status_code == 200, response.text[:300]

    async def store_plain_date(self, day: date, steps: int) -> None:
        """What a source without midnights leaves behind: a date and a total."""
        await self._execute(
            "INSERT INTO devices (device_type) VALUES ('plain-dates') ON CONFLICT DO NOTHING"
        )
        await self._execute(
            "INSERT INTO daily_activity (date, device_id, owner_id, source_id, steps) "
            "SELECT $1, id, $2, 'plain-dates', $3 FROM devices WHERE device_type = 'plain-dates'",
            day,
            self.owner,
            steps,
        )

    async def days(self, metric: str) -> list[tuple[str, int, float]]:
        async with httpx.AsyncClient(base_url=BASE_URL, timeout=60) as client:
            response = await client.get(
                f"/api/v2/metrics/{metric}/daily",
                params={"range": "all", "owner": str(self.owner)},
                headers={"X-API-Key": API_KEY} if API_KEY else {},
            )
        assert response.status_code == 200, response.text[:300]
        return [(b["day"], b["count"], b["value"]) for b in response.json()["buckets"]]


@pytest.fixture
async def person():
    person = _Person()
    await person.add()
    try:
        yield person
    finally:
        await person.leave()


def _midnight(zone: str, day: date) -> datetime:
    return datetime(day.year, day.month, day.day, tzinfo=ZoneInfo(zone)).astimezone(UTC)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("zone", "first", "hours"),
    [
        pytest.param(
            "America/Los_Angeles", date(2016, 3, 11), [24, 24, 23, 24, 24], id="LA-spring"
        ),
        pytest.param(
            "America/Los_Angeles", date(2016, 11, 4), [24, 24, 25, 24, 24], id="LA-autumn"
        ),
        pytest.param(
            "Europe/Istanbul", date(2015, 11, 6), [24, 24, 25, 24, 24], id="Istanbul-autumn"
        ),
        pytest.param("Asia/Kolkata", date(2016, 11, 4), [24, 24, 24, 24, 24], id="Kolkata"),
    ],
)
async def test_every_reading_is_in_exactly_one_day_before_and_after_the_zone_is_saved(
    person: _Person, zone: str, first: date, hours: list[int]
) -> None:
    local_days = [first + timedelta(days=n) for n in range(DAYS)]
    start, end = _midnight(zone, first), _midnight(zone, first + timedelta(days=DAYS))
    readings = []
    at = start
    while at < end:
        readings.append((at, 50.0 + at.astimezone(ZoneInfo(zone)).day))
        at += HALF_HOUR
    totals = [(_midnight(zone, day), 1000.0 * (n + 1)) for n, day in enumerate(local_days)]
    dated_totals = [
        (day.isoformat(), 1, value) for day, (_, value) in zip(local_days, totals, strict=True)
    ]
    await person.send("heart_rate", readings, WATCH)
    await person.send("step_count", totals, PHONE_TOTAL)

    await person.save_zone("UTC", 240)
    in_utc = await person.days("vital.heart_rate")
    assert sum(count for _, count, _ in in_utc) == len(readings)
    assert await person.days("activity.steps") == dated_totals

    await person.save_zone(zone)
    at_home = await person.days("vital.heart_rate")
    assert at_home == [
        (day.isoformat(), length * 2, 50.0 + day.day)
        for day, length in zip(local_days, hours, strict=True)
    ]
    assert at_home != in_utc
    assert await person.days("activity.steps") == dated_totals


@pytest.mark.asyncio
@pytest.mark.parametrize("zone", ZONES)
async def test_home_assistant_shows_todays_steps_at_home(person: _Person, zone: str) -> None:
    await person.save_zone(zone)
    today = datetime.now(ZoneInfo(zone)).date()
    yesterday = today - timedelta(days=1)
    engine = create_async_engine(DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://", 1))
    repository = TimescaleHealthSnapshotRepository(owner_id=person.owner)

    async def shown() -> tuple[int | None, dict[str, int | None]]:
        async with AsyncSession(engine) as session:
            everyone = await repository.fetch_snapshot(session)
            sources = await repository.fetch_snapshots_by_source(session)
        return everyone.steps_today, {s.source_id: s.steps_today for s in sources}

    try:
        await person.send("step_count", [(_midnight(zone, yesterday), 9000)], PHONE_TOTAL)
        await person.store_plain_date(yesterday, 8000)
        assert await shown() == (None, {})
        await person.send("step_count", [(_midnight(zone, today), 1200)], PHONE_TOTAL)
        assert await shown() == (1200, {PHONE_SOURCE: 1200})
        await person.store_plain_date(today, 1500)
        assert await shown() == (1500, {PHONE_SOURCE: 1200, "plain-dates": 1500})
    finally:
        await engine.dispose()


@pytest.mark.asyncio
@pytest.mark.parametrize("zone", ZONES)
@pytest.mark.parametrize("metric", ["resting_heart_rate", "walking_heart_rate_average"])
async def test_a_watchs_daily_value_keeps_its_date_when_the_day_starts_at_four(
    person: _Person, zone: str, metric: str
) -> None:
    metric_id = f"vital.{metric}"
    home = ZoneInfo(zone)
    dates = [date(2026, 11, 28) + timedelta(days=n) for n in range(4)]
    expected = [(day, 60.0 + n) for n, day in enumerate(dates)]
    for n, day in enumerate(dates):
        start = datetime(day.year, day.month, day.day, tzinfo=home)
        # The first sync of a day can come minutes after midnight.
        length = timedelta(minutes=10) if n == 1 else timedelta(hours=12, minutes=31)
        await person.send_watch_day(metric, start, start + length, 60.0 + n)
    await person.save_zone(zone, 240)
    basis = {"time_zone": zone, "day_boundary_minutes": 240}
    start = datetime(2026, 11, 28, tzinfo=home)
    end = datetime(2026, 12, 2, tzinfo=home)

    shown = await person.days(metric_id)

    engine = create_async_engine(DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://", 1))
    try:
        async with AsyncSession(engine) as session:
            series = await fetch_metric_daily_series(
                session, metric_id, start, end, owner_id=person.owner, **basis
            )
            coverage = await fetch_canonical_coverage(session, owner_id=person.owner, **basis)
            presence = await TimescaleYearRepository().day_presence(
                session, owner_id=person.owner, start=start, end=end, **basis
            )
    finally:
        await engine.dispose()

    assert [(day, value) for day, _, value in shown] == [
        (day.isoformat(), value) for day, value in expected
    ]
    assert [(row.day, row.value) for row in series] == expected
    assert [row["days_with_data"] for row in coverage if row["metric_id"] == metric_id] == [4]
    assert sorted(row.day for row in presence if row.metric_id == metric_id) == dates


@pytest.mark.asyncio
async def test_a_value_given_on_waking_stays_on_its_date(person: _Person) -> None:
    zone = "Europe/Istanbul"
    home = ZoneInfo(zone)
    woke = [
        datetime(2026, 11, 28, 7, 40, tzinfo=home),
        datetime(2026, 11, 29, 13, 5, tzinfo=home),
        datetime(2026, 11, 30, 23, 40, tzinfo=home),
    ]
    await person.save_zone(zone, 240)
    await person.send("resting_heart_rate", [(at, 55.0) for at in woke], "Ring")

    assert [day for day, _, _ in await person.days("vital.resting_heart_rate")] == [
        at.date().isoformat() for at in woke
    ]
