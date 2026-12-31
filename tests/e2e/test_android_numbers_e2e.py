"""What HealthSave for Android sends, and the numbers a person then reads.

Health Connect corrects a record under the same id: a step count grows during
the day, a night gets its stages in the morning. The phone then sends that record
again. These tests send it over HTTP on real Postgres and read the pages'
numbers: one record is one value, and it is the newest one.

Every test uses a fresh participant. Skipped unless ``E2E_BASE_URL`` +
``E2E_DATABASE_URL`` are set (``make e2e``).
"""

from __future__ import annotations

import hashlib
import json
import os
import secrets
from datetime import UTC, date, datetime, timedelta
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import asyncpg
import httpx
import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from storage.timescale.older_phone_uploads import settle_older_uploads

from scripts.participants import _zone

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

FIT = "com.google.android.apps.fitness"
SAMSUNG = "com.sec.android.app.shealth"
NIGHT = datetime(2026, 4, 9, 23, 0, tzinfo=UTC)
NOON = datetime(2026, 4, 10, 12, 0, tzinfo=UTC)


def _z(at: datetime) -> str:
    return f"{at.astimezone(UTC):%Y-%m-%dT%H:%M:%S}.000Z"


class _Person:
    def __init__(self) -> None:
        self.owner: UUID = uuid4()
        self.key = secrets.token_hex(24)
        self.phone = f"Pixel {self.owner.hex[:8]}"
        self.install: str | None = None
        self.older_server = False
        self.with_key = False

    async def rows(self, sql: str, *args) -> list[tuple]:
        conn = await asyncpg.connect(DATABASE_URL)
        try:
            return [tuple(row) for row in await conn.fetch(sql, *args)]
        finally:
            await conn.close()

    async def add(self) -> None:
        await self.rows(
            "INSERT INTO api_keys (key_hash, label, scope, owner_id) VALUES ($1, $2, 'ingest', $3)",
            hashlib.sha256(self.key.encode()).hexdigest(),
            f"e2e-android-{self.owner.hex[:8]}",
            self.owner,
        )

    async def leave(self) -> None:
        await self.rows("UPDATE api_keys SET revoked_at = NOW() WHERE owner_id = $1", self.owner)
        # All tests share one database, and some let the server look at every upload again.
        # It then reads those of this source: only the ones of people who are still there.
        await self.rows(
            "UPDATE raw_ingestion_log SET source_type = 'e2e-finished' WHERE id IN "
            "(SELECT raw_log_id FROM healthsave_sync_receipts WHERE owner_id = $1)",
            self.owner,
        )

    async def save_zone(self, zone: str) -> None:
        await self.rows(
            "INSERT INTO observatory_settings (owner_id, time_zone, day_boundary_minutes) "
            "VALUES ($1, $2, 240) ON CONFLICT (owner_id) DO UPDATE SET time_zone = $2",
            self.owner,
            zone,
        )

    async def post(self, body: dict, path: str = "/api/apple/batch") -> dict:
        sent = json.dumps(body).encode()
        headers = {"X-API-Key": self.key, "Content-Type": "application/json"}
        if self.with_key and body.get("samples"):
            # As the app does: the same samples make the same key, also a year later.
            made_from = f"sha256:{hashlib.sha256(sent).hexdigest()}"
            headers |= {
                "Idempotency-Key": made_from,
                "X-HealthSave-Payload-Hash": made_from,
                "X-HealthSave-Batch-ID": str(uuid4()),
                "X-HealthSave-Sync-Run-ID": str(uuid4()),
            }
        async with httpx.AsyncClient(base_url=BASE_URL, timeout=60) as client:
            response = await client.post(path, content=sent, headers=headers)
        assert response.status_code == 200, response.text[:300]
        return response.json()

    async def android(
        self, metric: str, samples: list[dict], *, batch: int = 0, of: int = 1, app: str = FIT
    ) -> None:
        described = {
            "source": self.phone,
            "source_bundle_id": app,
            "device_manufacturer": "Google",
            "device_model": self.phone,
            "source_revision_operating_system": "Android 16",
        }
        body = {
            "metric": metric,
            "batch_index": batch,
            "total_batches": of,
            "client_schema_version": 1,
            "bridge_install_id": self.install or str(self.owner),
            "samples": [{**described, **sample} for sample in samples],
        }
        from_android = {"client_platform": "android-health-connect"}
        if not self.older_server:
            await self.post({**from_android, **body})
            return
        # An older server did not look at the platform. It kept the whole upload.
        await self.post(body)
        await self.rows(
            "UPDATE raw_ingestion_log SET raw_payload = raw_payload || $2::jsonb "
            "WHERE raw_payload->>'bridge_install_id' = $1",
            self.install or str(self.owner),
            json.dumps(from_android),
        )

    async def iphone(
        self, metric: str, samples: list[dict], *, source: str | None = None, v2: bool = False
    ) -> None:
        await self.post(
            {
                "schema_version": 2,
                "metric": metric,
                "batch_index": 0,
                "total_batches": 1,
                "samples": [{"source": source or self.phone, **sample} for sample in samples],
                "deletions": [],
                "source_bundle_id": "com.healthsave.ios",
                "device": {"name": "iPhone", "model": "iPhone17,2"},
            },
            "/api/v2/apple/batch" if v2 else "/api/apple/batch",
        )

    async def everything(self) -> dict[str, list[tuple]]:
        """Every row of this person that a page can read, without the row's number."""
        rows = {
            table: await self.rows(
                f"SELECT (to_jsonb(t) - 'id' - 'session_id' - 'device_id')::text "  # noqa: S608
                f"FROM {table} AS t WHERE owner_id = $1 ORDER BY 1",
                self.owner,
            )
            for table in (
                "daily_activity",
                "sleep_stages",
                "workouts",
                "quantity_samples",
                "blood_oxygen",
            )
        }
        rows["nights"] = await self.nights()
        rows["values"] = await self.rows(
            "SELECT metric_id, interval_start, interval_end, numeric_value, code "
            "FROM canonical_observations WHERE owner_id = $1 AND status = 'active' "
            "ORDER BY 1, 2, 3, 4, 5",
            self.owner,
        )
        return rows

    async def daily(self, metric: str) -> list[tuple[int, float]]:
        async with httpx.AsyncClient(base_url=BASE_URL, timeout=60) as client:
            response = await client.get(
                f"/api/v2/metrics/{metric}/daily",
                params={"range": "all", "owner": str(self.owner)},
                headers={"X-API-Key": API_KEY} if API_KEY else {},
            )
        assert response.status_code == 200, response.text[:300]
        return [(b["count"], b["value"]) for b in response.json()["buckets"]]

    async def year(self, year: int) -> dict:
        async with httpx.AsyncClient(base_url=BASE_URL, timeout=60) as client:
            response = await client.get(
                f"/api/v2/year/{year}",
                params={"owner": str(self.owner)},
                headers={"X-API-Key": API_KEY} if API_KEY else {},
            )
        assert response.status_code == 200, response.text[:300]
        return response.json()

    async def day_rows(self, column: str = "steps") -> list[tuple[date, float]]:
        return await self.rows(
            f"SELECT date, {column} FROM daily_activity "  # noqa: S608
            f"WHERE owner_id = $1 AND {column} IS NOT NULL ORDER BY date",
            self.owner,
        )

    async def nights(self) -> list[tuple[datetime, float, float, float]]:
        """Each night the pages show: start, hours, deep hours, light hours."""
        return await self.rows(
            "SELECT start_time, total_duration_ms / 3600000.0::float8, "
            "deep_ms / 3600000.0::float8, light_ms / 3600000.0::float8 FROM sleep_sessions "
            "WHERE owner_id = $1 AND status = 'active' ORDER BY start_time",
            self.owner,
        )

    async def stages(self) -> list[tuple[datetime, str]]:
        return await self.rows(
            "SELECT time, stage FROM sleep_stages WHERE owner_id = $1 ORDER BY time, stage",
            self.owner,
        )

    async def active(self, metric: str) -> list[tuple]:
        return await self.rows(
            "SELECT interval_start, numeric_value, code FROM canonical_observations "
            "WHERE owner_id = $1 AND metric_id = $2 AND status = 'active' "
            "ORDER BY interval_start, numeric_value",
            self.owner,
            metric,
        )


@pytest.fixture
async def person():
    person = _Person()
    await person.add()
    # Nothing that is there already is theirs. All tests share one database, and no phone waits
    # while the server looks through hundreds of uploads for somebody new.
    await person.rows(
        "INSERT INTO phone_uploads_noted (owner_id, noted_until) "
        "SELECT $1::uuid, COALESCE(max(id), 0) FROM raw_ingestion_log",
        person.owner,
    )
    try:
        yield person
    finally:
        await person.leave()


def _reading(at: datetime, qty: float, record: str) -> dict:
    return {"date": _z(at), "qty": qty, "provider_object_id": record}


def _stage(record: str, place: int | None, start: datetime, hours: float, value: str) -> dict:
    return {
        "startDate": _z(start),
        "endDate": _z(start + timedelta(hours=hours)),
        "value": value,
        "provider_object_id": record if place is None else f"{record}#{place}",
    }


def _in_a_row(record: str, start: datetime, parts: list[tuple[float, str]], first: int = 0):
    samples = []
    for place, (hours, value) in enumerate(parts, start=first):
        samples.append(_stage(record, place, start, hours, value))
        start += timedelta(hours=hours)
    return samples


async def test_a_corrected_step_record_counts_once(person: _Person) -> None:
    await person.android("step_count", [_reading(NOON, 5000, "s1")])
    await person.android("step_count", [_reading(NOON, 5200, "s1")])
    assert await person.daily("activity.steps") == [(1, 5200.0)]


async def test_a_record_that_grows_shows_its_newest_value(person: _Person) -> None:
    for steps in (2000, 5000, 8200):
        await person.android(
            "step_count", [_reading(NOON, steps, "day"), _reading(NOON, 300, "walk")]
        )
    assert await person.daily("activity.steps") == [(2, 8500.0)]
    assert await person.day_rows() == [(NOON.date(), 8500)]


@pytest.mark.parametrize(
    ("metric", "canonical", "table"),
    [
        ("body_mass", "body.weight", "quantity_samples"),
        ("heart_rate_variability_rmssd", "vital.hrv_rmssd", "quantity_samples"),
        ("oxygen_saturation", "vital.blood_oxygen", "blood_oxygen"),
        ("body_temperature", "body.temperature", "body_temperature"),
    ],
)
async def test_a_record_that_moves_in_time_leaves_no_old_reading(
    person: _Person, metric: str, canonical: str, table: str
) -> None:
    later = NOON + timedelta(minutes=20)
    value = {"oxygen_saturation": 96, "body_temperature": 37}.get(metric, 70)
    await person.android(metric, [_reading(NOON, value, "r1")])
    assert [row[0] for row in await person.active(canonical)] == [NOON]
    await person.android(metric, [_reading(later, value, "r1")])
    assert [row[0] for row in await person.active(canonical)] == [later]
    assert await person.rows(
        f"SELECT time FROM {table} WHERE owner_id = $1",  # noqa: S608
        person.owner,
    ) == [(later,)]


async def test_one_record_may_feed_two_metrics(person: _Person) -> None:
    await person.android("blood_pressure_systolic", [_reading(NOON, 120, "bp1")])
    await person.android("blood_pressure_diastolic", [_reading(NOON, 80, "bp1")])
    systolic = await person.active("blood_pressure.systolic")
    diastolic = await person.active("blood_pressure.diastolic")
    assert [row[1] for row in systolic + diastolic] == [120.0, 80.0]


async def test_an_edited_workout_is_one_workout(person: _Person) -> None:
    def run(start: datetime, minutes: int) -> dict:
        return {
            "name": "Running",
            "start": _z(start),
            "end": _z(start + timedelta(minutes=minutes)),
            "duration": minutes * 60,
            "provider_object_id": "w1",
        }

    await person.android("workouts", [run(NOON, 45)])
    await person.android("workouts", [run(NOON, 50)])
    await person.android("workouts", [run(NOON - timedelta(minutes=5), 55)])
    assert await person.rows(
        "SELECT start_time, duration_ms FROM workouts WHERE owner_id = $1", person.owner
    ) == [(NOON - timedelta(minutes=5), 55 * 60000)]
    assert len(await person.active("workout.session")) == 1


async def test_a_night_that_gets_its_stages_later_is_one_night(person: _Person) -> None:
    await person.android("sleep_analysis", [_stage("n1", None, NIGHT, 8, "Asleep")])
    assert await person.nights() == [(NIGHT, 8.0, 0.0, 8.0)]
    await person.android(
        "sleep_analysis",
        _in_a_row("n1", NIGHT, [(3, "Core"), (2, "Deep"), (3, "Core")]),
    )
    assert len(await person.active("sleep.stage")) == 3
    assert await person.nights() == [(NIGHT, 8.0, 2.0, 6.0)]
    assert [stage for _, stage in await person.stages()] == ["core", "deep", "core"]


async def test_a_corrected_sleep_start_leaves_one_night(person: _Person) -> None:
    earlier = NIGHT - timedelta(minutes=15)
    await person.android("sleep_analysis", [_stage("n1", None, NIGHT, 8, "Asleep")])
    await person.android("sleep_analysis", [_stage("n1", None, earlier, 8.25, "Asleep")])
    assert await person.nights() == [(earlier, 8.25, 0.0, 8.25)]
    assert await person.stages() == [(earlier, "asleep")]


async def test_a_deep_stage_that_moves_is_there_once(person: _Person) -> None:
    for before in (2.0, 2.5):
        await person.android(
            "sleep_analysis",
            _in_a_row("n1", NIGHT, [(before, "Core"), (1, "Deep"), (7 - before, "Core")]),
        )
    deep = [at for at, stage in await person.stages() if stage == "deep"]
    assert deep == [NIGHT + timedelta(hours=2.5)]
    assert await person.nights() == [(NIGHT, 8.0, 1.0, 7.0)]


async def test_a_night_with_fewer_stages_than_before_keeps_none_of_the_old(
    person: _Person,
) -> None:
    await person.android(
        "sleep_analysis",
        _in_a_row("n1", NIGHT, [(2, "Core"), (1, "Deep"), (2, "Core"), (1, "REM"), (2, "Core")]),
    )
    await person.android(
        "sleep_analysis", _in_a_row("n1", NIGHT, [(4, "Core"), (1, "Deep"), (3, "Core")])
    )
    assert await person.nights() == [(NIGHT, 8.0, 1.0, 7.0)]
    assert len(await person.stages()) == 3


async def test_a_night_cut_into_two_uploads_is_one_night(person: _Person) -> None:
    parts = [(1, "Core"), (1, "Deep"), (1, "REM"), (1, "Core")]
    second = NIGHT + timedelta(hours=4)
    for _ in range(2):
        await person.android("sleep_analysis", _in_a_row("n1", NIGHT, parts), batch=0, of=2)
        await person.android(
            "sleep_analysis", _in_a_row("n1", second, parts, first=4), batch=1, of=2
        )
    assert await person.nights() == [(NIGHT, 8.0, 2.0, 4.0)]
    assert len(await person.active("sleep.stage")) == 8
    changed = [(2, "Core"), (1, "Deep"), (1, "Core")]
    await person.android("sleep_analysis", _in_a_row("n1", NIGHT, changed), batch=0, of=2)
    await person.android(
        "sleep_analysis", _in_a_row("n1", second, [(4, "Core")], first=3), batch=1, of=2
    )
    assert await person.nights() == [(NIGHT, 8.0, 1.0, 7.0)]
    assert len(await person.active("sleep.stage")) == 4


async def test_two_nights_stay_two_nights(person: _Person) -> None:
    next_night = NIGHT + timedelta(days=1)
    await person.android(
        "sleep_analysis",
        [_stage("n1", None, NIGHT, 8, "Asleep"), _stage("n2", None, next_night, 7, "Asleep")],
    )
    await person.android("sleep_analysis", [_stage("n2", None, next_night, 7.5, "Asleep")])
    assert [(start, hours) for start, hours, *_ in await person.nights()] == [
        (NIGHT, 8.0),
        (next_night, 7.5),
    ]


@pytest.mark.parametrize("zone", ["America/Los_Angeles", "Europe/Istanbul", "Asia/Kolkata"])
async def test_phone_steps_fill_the_day_table_in_the_persons_zone(
    person: _Person, zone: str
) -> None:
    await person.save_zone(zone)
    first = date(2026, 3, 6)
    days = [first + timedelta(days=n) for n in range(40)]
    samples = []
    for day in days:
        midnight = datetime(day.year, day.month, day.day, tzinfo=ZoneInfo(zone))
        for n, (hour, steps) in enumerate(((0, 100), (3, 400), (12, 5000), (23, 2500))):
            at = midnight.replace(hour=hour, minute=30)
            samples.append(_reading(at, steps, f"{day}-{n}"))
    await person.android("step_count", samples)
    assert await person.day_rows() == [(day, 8000) for day in days]
    headline = [h for h in (await person.year(2026))["headlines"] if h["id"] == "steps"]
    assert headline and headline[0]["value"] == 8000.0, headline


async def test_two_step_apps_on_one_phone_are_not_added_up(person: _Person) -> None:
    await person.android("step_count", [_reading(NOON, 8000, "fit")], app=FIT)
    await person.android(
        "step_count", [_reading(NOON + timedelta(minutes=1), 7600, "samsung")], app=SAMSUNG
    )
    assert await person.day_rows() == [(NOON.date(), 8000)]


async def test_two_sleep_apps_on_one_phone_are_not_added_up(person: _Person) -> None:
    short = [(1, "Core"), (1, "Deep"), (3, "Core")]
    night = [(2, "Core"), (2, "Deep"), (3, "Core")]
    later = NIGHT + timedelta(minutes=2)
    nap = NIGHT + timedelta(hours=9)
    await person.android("sleep_analysis", _in_a_row("a", NIGHT, short), app=FIT)
    assert await person.nights() == [(NIGHT, 5.0, 1.0, 4.0)]
    await person.android("sleep_analysis", _in_a_row("b", later, night), app=SAMSUNG)
    assert await person.nights() == [(later, 7.0, 2.0, 5.0)]
    assert len(await person.stages()) == 3
    await person.android("sleep_analysis", _in_a_row("nap", nap, [(1, "Core")]), app=FIT)
    assert await person.nights() == [(later, 8.0, 2.0, 6.0)]
    await person.android("sleep_analysis", _in_a_row("b", later, [(1, "Core")]), app=SAMSUNG)
    assert await person.nights() == [(NIGHT, 6.0, 1.0, 5.0)]


async def test_sleep_apps_that_do_not_overlap_both_count(person: _Person) -> None:
    """Two nights that touch, and a nap of the app that has less sleep in the night."""
    second = NIGHT + timedelta(hours=3)
    await person.android("sleep_analysis", _in_a_row("a", NIGHT, [(3, "Core")]), app=FIT)
    await person.android("sleep_analysis", _in_a_row("b", second, [(4, "Deep")]), app=SAMSUNG)
    assert await person.nights() == [(NIGHT, 7.0, 4.0, 3.0)]
    nap = NIGHT + timedelta(hours=14)
    await person.android("sleep_analysis", _in_a_row("nap", nap, [(1, "Core")]), app=FIT)
    assert await person.nights() == [(NIGHT, 7.0, 4.0, 3.0), (nap, 1.0, 0.0, 1.0)]

    # The first app corrects its night: now it holds the other one's too, and more sleep.
    await person.android("sleep_analysis", _in_a_row("a", NIGHT, [(8, "Core")]), app=FIT)
    assert await person.nights() == [(NIGHT, 8.0, 0.0, 8.0), (nap, 1.0, 0.0, 1.0)]
    await person.android("sleep_analysis", _in_a_row("a", NIGHT, [(3, "Core")]), app=FIT)
    assert await person.nights() == [(NIGHT, 7.0, 4.0, 3.0), (nap, 1.0, 0.0, 1.0)]


async def test_the_other_day_totals_are_filled_too(person: _Person) -> None:
    for metric, column, qty in (
        ("distance_walking_running", "distance_m", 1200.0),
        ("flights_climbed", "floors_climbed", 7),
        ("active_energy_burned", "active_calories", 310.0),
    ):
        await person.android(metric, [_reading(NOON, qty, metric)])
        assert await person.day_rows(column) == [(NOON.date(), qty)], metric


async def _settle_older_uploads():
    engine = create_async_engine(DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://"))
    try:
        return await settle_older_uploads(async_sessionmaker(engine, expire_on_commit=False))
    finally:
        await engine.dispose()


async def _some_days(person: _Person) -> None:
    """Records that are corrected, grow, move and lose parts; sent in seven rounds."""
    for steps in (2000, 5000, 8200):
        await person.android(
            "step_count", [_reading(NOON, steps, "day"), _reading(NOON, 300, "walk")]
        )
    late = NOON.replace(hour=23, minute=50)
    await person.android("step_count", [_reading(late, 900, "late")], app=SAMSUNG)
    await person.android("step_count", [_reading(late + timedelta(hours=1), 950, "late")])
    for minutes, value in ((0, 70), (20, 71)):
        at = NOON + timedelta(minutes=minutes)
        await person.android("body_mass", [_reading(at, value, "m1")])
        await person.android("oxygen_saturation", [_reading(at, 96, "o1")])
        await person.android(
            "workouts",
            [
                {
                    "name": "Running",
                    "start": _z(at),
                    "end": _z(at + timedelta(minutes=30)),
                    "duration": 1800,
                    "provider_object_id": "w1",
                }
            ],
        )
    await person.android("sleep_analysis", [_stage("n1", None, NIGHT, 8, "Asleep")])
    parts = [(1, "Core"), (1, "Deep"), (1, "REM"), (1, "Core")]
    second = NIGHT + timedelta(hours=4)
    await person.android("sleep_analysis", _in_a_row("n1", NIGHT, parts), batch=0, of=2)
    await person.android("sleep_analysis", _in_a_row("n1", second, parts, first=4), batch=1, of=2)
    moved = NIGHT + timedelta(minutes=15)
    await person.android("sleep_analysis", _in_a_row("n1", moved, [(3, "Core"), (1, "Deep")]))


def _same(found: dict[str, list[tuple]], wanted: dict[str, list[tuple]]) -> None:
    for table, rows in wanted.items():
        assert set(found[table]) - set(rows) == set(), table
        assert set(rows) - set(found[table]) == set(), table
        assert len(found[table]) == len(rows), table


async def _back_to_before(person: _Person) -> tuple:
    return (await person.rows("SELECT * FROM undo_phone_record_changes()"))[0]


async def test_uploads_an_older_server_took_give_the_same_numbers(person: _Person) -> None:
    now = _Person()
    await now.add()
    now.phone = person.phone
    try:
        await _some_days(now)
        person.older_server = True
        await _some_days(person)
        before = await person.everything()
        wanted = {
            table: [
                tuple(
                    v.replace(str(now.owner), str(person.owner)) if isinstance(v, str) else v
                    for v in row
                )
                for row in rows
            ]
            for table, rows in (await now.everything()).items()
        }
        assert before != wanted
        settled = await _settle_older_uploads()
        assert settled.uploads >= 15 and settled.skipped == 0
        _same(await person.everything(), wanted)

        assert (await _settle_older_uploads()).uploads == 0
        _same(await person.everything(), wanted)

        put_back, _, values = await _back_to_before(person)
        assert put_back > 0 and values > 0
        _same(await person.everything(), before)

        # The new version again, after some time on the older one.
        assert (await _settle_older_uploads()).skipped == 0
        _same(await person.everything(), wanted)
    finally:
        await now.leave()


async def test_an_upload_after_the_older_ones_is_not_undone(person: _Person) -> None:
    person.older_server = True
    for steps in (5000, 5200):
        await person.android("step_count", [_reading(NOON, steps, "s1")])
    await _settle_older_uploads()
    assert await person.day_rows() == [(NOON.date(), 5200)]
    person.older_server = False
    await person.android("step_count", [_reading(NOON, 6000, "s1")])
    assert await person.daily("activity.steps") == [(1, 6000.0)]
    _, changed_since, _ = await _back_to_before(person)
    assert changed_since >= 1
    assert await person.day_rows() == [(NOON.date(), 6000)]
    await _settle_older_uploads()
    assert await person.daily("activity.steps") == [(1, 6000.0)]


async def test_the_way_back_a_second_time_changes_nothing(person: _Person) -> None:
    """The repair put a row aside and back, and an upload since then took it away. The first
    run passes over the second change and puts the row back; it has to stay after that."""
    person.older_server = True
    await person.android("body_mass", [_reading(NOON, 70, "m1")])
    before = await person.everything()
    kept = (
        await person.rows(
            "DELETE FROM quantity_samples AS t WHERE owner_id = $1 RETURNING to_jsonb(t)::text",
            person.owner,
        )
    )[0][0]
    for row_before, row_after in ((kept, None), (None, kept)):
        await person.rows(
            "INSERT INTO phone_record_changes (owner_id, raw_id, table_name, row_before, row_after)"
            " VALUES ($1, 0, 'quantity_samples', $2::jsonb, $3::jsonb)",
            person.owner,
            row_before,
            row_after,
        )
    put_back, changed_since, _ = await _back_to_before(person)
    assert put_back >= 1 and changed_since >= 1
    _same(await person.everything(), before)
    assert await _back_to_before(person) == (0, 0, 0)
    _same(await person.everything(), before)
    assert (await _settle_older_uploads()).skipped == 0


async def test_two_records_with_one_time_and_value_leave_no_older_value(person: _Person) -> None:
    person.older_server = True
    later = NOON + timedelta(hours=2)
    await person.android("step_count", [_reading(later, 1200, "a"), _reading(NOON, 300, "b")])
    await person.android("step_count", [_reading(NOON, 1200, "a")])
    await person.android("step_count", [_reading(NOON, 1200, "b")])
    await _settle_older_uploads()
    assert await person.active("activity.steps") == [(NOON, 1200.0, None)]
    assert await person.day_rows() == [(NOON.date(), 1200)]


async def test_a_new_time_zone_counts_the_days_again(person: _Person) -> None:
    await person.save_zone("UTC")
    late = NOON.replace(hour=23, minute=30)
    await person.android("step_count", [_reading(NOON, 4000, "a"), _reading(late, 700, "b")])
    assert await person.day_rows() == [(NOON.date(), 4700)]
    engine = create_async_engine(DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://"))
    try:
        async with async_sessionmaker(engine)() as session:
            label = f"e2e-android-{person.owner.hex[:8]}"
            assert await _zone(session, label, "Europe/Istanbul") == 0
    finally:
        await engine.dispose()
    assert await person.day_rows() == [
        (NOON.date(), 4000),
        (NOON.date() + timedelta(days=1), 700),
    ]


async def test_an_iphone_upload_is_stored_as_before(person: _Person) -> None:
    for minute, steps in ((0, 500), (5, 700)):
        at = NOON + timedelta(minutes=minute)
        await person.iphone(
            "step_count",
            [
                {
                    "uuid": str(uuid4()).upper(),
                    "startDate": _z(at),
                    "endDate": _z(at + timedelta(minutes=5)),
                    "date": _z(at),
                    "qty": steps,
                    "unit": "count",
                    "tzOffsetMinutes": 0,
                }
            ],
        )
    assert await person.day_rows() == []
    assert len(await person.active("activity.steps")) == 2
    assert await person.rows(
        "SELECT count(*) FROM canonical_observations "
        "WHERE owner_id = $1 AND (provenance ? 'phone_record_id' OR provenance ? 'phone_app_id')",
        person.owner,
    ) == [(0,)]
