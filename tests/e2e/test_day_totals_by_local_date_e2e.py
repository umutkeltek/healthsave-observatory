"""A day's total is filed under the phone's own date, on real Postgres.

Phones send step totals and activity rings the way HealthSave does: one total per
day, named by the moment of its midnight and by ``localDate``. The tests fly them
east and west, and put a server into the state that versions before migration 043
left behind, to prove what the migration moves, what it leaves alone, and that all
of it can be taken back.

Skipped unless ``E2E_BASE_URL`` + ``E2E_DATABASE_URL`` are set (``make e2e``).
"""

from __future__ import annotations

import hashlib
import json
import os
import random
import secrets
from datetime import UTC, date, datetime, timedelta
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import asyncpg
import httpx
import pytest

BASE_URL = os.getenv("E2E_BASE_URL")
DATABASE_URL = os.getenv("E2E_DATABASE_URL")
API_KEY = os.getenv("E2E_API_KEY", "")

pytestmark = [
    pytest.mark.e2e,
    pytest.mark.asyncio,
    pytest.mark.skipif(
        not BASE_URL or not DATABASE_URL,
        reason="set E2E_BASE_URL + E2E_DATABASE_URL to run e2e (see `make e2e`)",
    ),
]

ISTANBUL, NEW_YORK, TOKYO = "Europe/Istanbul", "America/New_York", "Asia/Tokyo"
FIRST = date(2026, 5, 4)
STEPS = "HealthKit Statistics"
RINGS = "HealthSave"


def _day(n: int) -> date:
    return FIRST + timedelta(days=n)


class _Phone:
    def __init__(self, route: str, model: str) -> None:
        self.route = route
        self.owner: UUID = uuid4()
        self.key = secrets.token_hex(24)
        self.model = model
        self.db: asyncpg.Connection

    async def send(self, metric: str, samples: list[dict], deletions: tuple = ()) -> dict:
        async with httpx.AsyncClient(base_url=BASE_URL, timeout=60) as client:
            response = await client.post(
                self.route,
                json={
                    "schema_version": 2,
                    "metric": metric,
                    "batch_index": 0,
                    "total_batches": 1,
                    "samples": samples,
                    "deletions": [{"uuid": uid} for uid in deletions],
                    "source_bundle_id": "com.healthsave.ios",
                    "device": {"name": "iPhone", "model": self.model},
                },
                headers={"X-API-Key": self.key},
            )
        assert response.status_code == 200, response.text[:300]
        return response.json()

    async def steps(self, zone: str, totals: dict[int, float], *, named: bool = True) -> None:
        await self.send(
            "step_count",
            [
                {**_total(zone, _day(n), named=named), "qty": qty, "unit": "count", "source": STEPS}
                for n, qty in totals.items()
            ],
        )

    async def rings(self, zone: str, totals: dict[int, float], *, named: bool = True) -> None:
        await self.send(
            "activity_summaries",
            [
                {**_total(zone, _day(n), named=named), "active_energy": kcal, "stand_hours": 12}
                for n, kcal in totals.items()
            ],
        )

    async def stored(self, column: str, device: str) -> dict[int, float]:
        rows = await self.db.fetch(
            f"SELECT date, {column} AS value FROM daily_activity AS a "
            "JOIN devices AS d ON d.id = a.device_id "
            f"WHERE a.owner_id = $1 AND d.device_type = $2 AND {column} IS NOT NULL ORDER BY date",
            self.owner,
            device,
        )
        return {(row["date"] - FIRST).days: row["value"] for row in rows}

    async def shown(self, metric: str = "activity.steps") -> dict[int, float]:
        async with httpx.AsyncClient(base_url=BASE_URL, timeout=60) as client:
            response = await client.get(
                f"/api/v2/metrics/{metric}/daily",
                params={"range": "all", "owner": str(self.owner)},
                headers={"X-API-Key": API_KEY} if API_KEY else {},
            )
        assert response.status_code == 200, response.text[:300]
        return {
            (date.fromisoformat(b["day"]) - FIRST).days: b["value"]
            for b in response.json()["buckets"]
        }

    async def zone(self, zone: str) -> None:
        await self.db.execute(
            "INSERT INTO observatory_settings (owner_id, time_zone, day_boundary_minutes) "
            "VALUES ($1, $2, 0) "
            "ON CONFLICT (owner_id) DO UPDATE SET time_zone = EXCLUDED.time_zone",
            self.owner,
            zone,
        )

    async def everything(self) -> tuple[list, list]:
        """Every stored day and the state of every total, to compare before and after."""
        days = await self.db.fetch(
            "SELECT to_jsonb(a)::text AS row FROM daily_activity AS a "
            "WHERE owner_id = $1 ORDER BY device_id, date",
            self.owner,
        )
        totals = await self.db.fetch(
            "SELECT id, status FROM canonical_observations WHERE owner_id = $1 ORDER BY id",
            self.owner,
        )
        return [row["row"] for row in days], [tuple(row) for row in totals]

    async def as_the_old_server_left_it(self) -> None:
        """Write the kept uploads again the way versions before 043 did."""
        await self.db.execute("DELETE FROM daily_activity WHERE owner_id = $1", self.owner)
        await self.db.execute(
            "UPDATE canonical_observations SET status = 'active', "
            "provenance = provenance - 'local_date' WHERE owner_id = $1",
            self.owner,
        )
        uploads = await self.db.fetch(
            "SELECT DISTINCT raw.id, raw.raw_payload->>'metric' AS metric, "
            "raw.raw_payload->'samples' AS samples FROM healthsave_sync_receipts AS receipt "
            "JOIN raw_ingestion_log AS raw ON raw.id = receipt.raw_log_id "
            "WHERE receipt.owner_id = $1 ORDER BY raw.id",
            self.owner,
        )
        for upload in uploads:
            for sample in json.loads(upload["samples"]):
                rings = upload["metric"] == "activity_summaries"
                await self.db.execute(
                    "INSERT INTO daily_activity (date, device_id, owner_id, source_id, steps, "
                    "active_calories, stand_hours) "
                    "SELECT $1, id, $2, $3, $4, $5, $6 FROM devices WHERE device_type = $7 "
                    "ON CONFLICT (date, device_id, owner_id) DO UPDATE SET "
                    "steps = COALESCE(EXCLUDED.steps, daily_activity.steps), "
                    "active_calories = COALESCE(EXCLUDED.active_calories, "
                    "daily_activity.active_calories), "
                    "stand_hours = COALESCE(EXCLUDED.stand_hours, daily_activity.stand_hours)",
                    datetime.fromisoformat(sample["date"]).astimezone(UTC).date(),
                    self.owner,
                    None if rings else "apple-health-healthsave",
                    None if rings else int(sample["qty"]),
                    sample.get("active_energy"),
                    sample.get("stand_hours"),
                    RINGS if rings else STEPS,
                )

    async def steps_to_the_old_version(self, zone: str, totals: dict[int, float]) -> None:
        """One upload as versions before 043 took it: kept, and filed under the UTC date."""
        device = await self.db.fetchval("SELECT id FROM devices WHERE device_type = $1", STEPS)
        before = await self.stored("steps", STEPS)
        await self.steps(zone, totals)
        write = (
            "INSERT INTO daily_activity (date, device_id, owner_id, source_id, steps) "
            "VALUES ($1, $2, $3, 'apple-health-healthsave', $4) "
            "ON CONFLICT (date, device_id, owner_id) DO UPDATE SET steps = EXCLUDED.steps"
        )
        for n in totals:
            if n in before:
                await self.db.execute(write, _day(n), device, self.owner, before[n])
            else:
                await self.db.execute(
                    "DELETE FROM daily_activity WHERE owner_id = $1 AND date = $2",
                    self.owner,
                    _day(n),
                )
        for n, qty in totals.items():
            midnight = datetime.fromisoformat(_total(zone, _day(n), named=True)["date"])
            await self.db.execute(
                write, midnight.astimezone(UTC).date(), device, self.owner, int(qty)
            )

    async def refile(self) -> asyncpg.Record:
        return await self.db.fetchrow("SELECT * FROM refile_day_totals()")

    async def undo(self) -> asyncpg.Record:
        return await self.db.fetchrow("SELECT * FROM undo_day_total_moves()")


def _total(zone: str, day: date, *, named: bool) -> dict:
    home = ZoneInfo(zone)
    start = datetime(day.year, day.month, day.day, tzinfo=home)
    after = day + timedelta(days=1)
    end = datetime(after.year, after.month, after.day, tzinfo=home)
    moments = {
        key: f"{at.astimezone(UTC):%Y-%m-%dT%H:%M:%S}Z"
        for key, at in (("date", start), ("startDate", start), ("endDate", end))
    }
    if not named:
        return {"date": moments["date"]}
    return {
        **moments,
        "localDate": day.isoformat(),
        "tzOffsetMinutes": int(start.utcoffset().total_seconds() // 60),
        "aggregation": "day_total",
    }


@pytest.fixture(params=["/api/apple/batch", "/api/v2/apple/batch"], ids=["v1", "v2"])
async def phones(request):
    """Phones, each with its own key; ``phones(other)`` is a second one on the same key."""
    db = await asyncpg.connect(DATABASE_URL)
    keys: list[UUID] = []

    async def phone(same_key_as: _Phone | None = None, model: str = "iPhone17,2") -> _Phone:
        new = _Phone(request.param, model)
        new.db = db
        if same_key_as is not None:
            new.owner, new.key = same_key_as.owner, same_key_as.key
            return new
        await db.execute(
            "INSERT INTO api_keys (key_hash, label, scope, owner_id) VALUES ($1, $2, 'ingest', $3)",
            hashlib.sha256(new.key.encode()).hexdigest(),
            f"e2e-local-date-{new.owner.hex[:8]}",
            new.owner,
        )
        keys.append(new.owner)
        return new

    try:
        yield phone
    finally:
        for table in ("daily_activity", "day_total_moves", "canonical_observations"):
            await db.execute(f"DELETE FROM {table} WHERE owner_id = ANY($1)", keys)
        await db.execute("DELETE FROM healthsave_sync_receipts WHERE owner_id = ANY($1)", keys)
        await db.execute("UPDATE api_keys SET revoked_at = NOW() WHERE owner_id = ANY($1)", keys)
        await db.close()


@pytest.mark.parametrize("zone", [TOKYO, ISTANBUL, "UTC", NEW_YORK, "Pacific/Kiritimati"])
async def test_a_day_is_stored_under_the_date_the_phone_gives(phones, zone) -> None:
    phone = await phones()
    await phone.steps(zone, {0: 4000, 1: 5000})
    await phone.rings(zone, {0: 400, 1: 500})

    assert await phone.stored("steps", STEPS) == {0: 4000, 1: 5000}
    assert await phone.stored("active_calories", RINGS) == {0: 400, 1: 500}


async def test_an_upload_that_names_no_day_is_stored_as_before(phones) -> None:
    phone = await phones()
    await phone.steps(ISTANBUL, {0: 4000, 1: 5000}, named=False)
    await phone.steps(NEW_YORK, {5: 6000}, named=False)
    await phone.rings(ISTANBUL, {0: 400}, named=False)

    assert await phone.stored("steps", STEPS) == {-1: 4000, 0: 5000, 5: 6000}
    assert await phone.stored("active_calories", RINGS) == {-1: 400}


@pytest.mark.parametrize(("home", "away"), [(NEW_YORK, ISTANBUL), (ISTANBUL, NEW_YORK)])
async def test_a_flight_leaves_every_day_right_and_counted_once(phones, home, away) -> None:
    phone = await phones()
    await phone.zone(home)
    await phone.steps(home, {n: 1000 + n for n in range(6)})
    await phone.rings(home, {n: 100 + n for n in range(6)})

    # After landing the phone cuts its last days at the new midnight and sends them again.
    await phone.steps(away, {n: 2000 + n for n in range(3, 7)})
    await phone.rings(away, {n: 200 + n for n in range(3, 7)})
    landed = {0: 1000, 1: 1001, 2: 1002, 3: 2003, 4: 2004, 5: 2005, 6: 2006}
    assert await phone.stored("steps", STEPS) == landed
    assert await phone.stored("active_calories", RINGS) == {
        n: value - 900 if value < 2000 else value - 1800 for n, value in landed.items()
    }
    assert await phone.shown() == landed

    # And back again: the totals of the first zone count once more.
    await phone.steps(home, {n: 3000 + n for n in range(4, 8)})
    back = {**landed, 4: 3004, 5: 3005, 6: 3006, 7: 3007}
    assert await phone.stored("steps", STEPS) == back
    assert await phone.shown() == back


async def test_phones_in_two_zones_do_not_replace_each_other(phones) -> None:
    one, other = await phones(), await phones()
    await one.steps(ISTANBUL, {0: 4000, 1: 5000})
    await other.steps(NEW_YORK, {0: 100, 1: 200})
    await one.rings(ISTANBUL, {0: 400})
    await other.rings(NEW_YORK, {0: 10})
    assert await one.stored("steps", STEPS) == {0: 4000, 1: 5000}
    assert await other.stored("steps", STEPS) == {0: 100, 1: 200}
    assert await one.stored("active_calories", RINGS) == {0: 400}
    assert await other.stored("active_calories", RINGS) == {0: 10}

    # A second model on the same key: its total stays beside the first one's.
    second = await phones(one, "iPhone15,4")
    await second.steps(NEW_YORK, {0: 300})
    totals = await one.db.fetch(
        "SELECT numeric_value, status FROM canonical_observations WHERE owner_id = $1 "
        "AND interval_start < $2 ORDER BY 1",
        one.owner,
        datetime(2026, 5, 4, 12, tzinfo=UTC),
    )
    assert [tuple(row) for row in totals] == [(300, "active"), (4000, "active")]


async def test_the_update_moves_days_that_an_upload_proves(phones) -> None:
    phone = await phones()
    await phone.steps(NEW_YORK, {n: 1000 + n for n in range(4)})
    await phone.steps(ISTANBUL, {n: 2000 + n for n in range(3, 7)})
    await phone.rings(ISTANBUL, {n: 200 + n for n in range(3, 7)})
    right = await phone.everything()
    await phone.as_the_old_server_left_it()
    # Day 3, seen from Istanbul, had replaced day 2.
    assert await phone.stored("steps", STEPS) == {
        0: 1000, 1: 1001, 2: 2003, 3: 2004, 4: 2005, 5: 2006,
    }  # fmt: skip
    before = await phone.everything()

    done = await phone.refile()

    assert await phone.everything() == right
    assert done["days_moved"] >= 8
    assert done["totals_replaced"] >= 1

    again = await phone.refile()
    assert (again["days_moved"], again["totals_replaced"]) == (0, 0)
    assert await phone.everything() == right

    back = await phone.undo()
    assert back["days_changed_since"] == 0
    assert await phone.everything() == before
    assert tuple(await phone.undo()) == (0, 0, 0)

    await phone.refile()
    assert await phone.everything() == right


async def test_a_day_that_nothing_proves_stays(phones) -> None:
    phone = await phones()
    await phone.steps(ISTANBUL, {0: 4000, 1: 5000, 2: 6000}, named=False)
    await phone.steps(ISTANBUL, {n: 7000 + n for n in range(6, 10)})
    await phone.as_the_old_server_left_it()
    # Somebody wrote another number; the upload no longer explains what is stored.
    await phone.db.execute(
        "UPDATE daily_activity SET steps = 1 WHERE owner_id = $1 AND date = $2",
        phone.owner,
        _day(7),
    )
    await phone.refile()

    # 0 to 2 name no day. Day 6 cannot move, because the unexplained 1 stands on its place.
    # Day 9 lies on the date of day 8 and moves; day 8 comes back from its upload.
    assert await phone.stored("steps", STEPS) == {
        -1: 4000, 0: 5000, 1: 6000, 5: 7006, 6: 7007, 7: 1, 8: 7008, 9: 7009,
    }  # fmt: skip


async def test_the_way_back_keeps_what_came_after_the_update(phones) -> None:
    phone = await phones()
    await phone.steps(ISTANBUL, {0: 4000, 5: 5000})
    await phone.as_the_old_server_left_it()
    await phone.refile()
    await phone.steps(ISTANBUL, {5: 5500})

    back = await phone.undo()

    assert back["days_changed_since"] == 1
    assert await phone.stored("steps", STEPS) == {-1: 4000, 4: 5000, 5: 5500}


async def test_days_that_differ_by_one_step_stay_apart(phones) -> None:
    phone = await phones()
    totals = {n: 5000 + n for n in range(8)}
    await phone.steps(ISTANBUL, totals)
    await phone.as_the_old_server_left_it()
    for _ in range(3):
        await phone.refile()
        assert await phone.stored("steps", STEPS) == totals


async def test_two_updates_with_the_old_version_between_can_be_taken_back(phones) -> None:
    phone = await phones()
    await phone.steps(ISTANBUL, {0: 4000, 1: 5000})
    await phone.as_the_old_server_left_it()
    before = await phone.everything()
    await phone.refile()
    # The old version runs again and files the next uploads its own way.
    await phone.as_the_old_server_left_it()
    await phone.refile()
    assert await phone.stored("steps", STEPS) == {0: 4000, 1: 5000}

    back = await phone.undo()

    assert (back["days_put_back"] >= 3, back["days_changed_since"]) == (True, 0)
    assert await phone.everything() == before


async def test_a_second_run_after_the_way_back_finds_every_day(phones) -> None:
    week = {n: 1000 + n for n in range(1, 6)}

    # A past day changed before the way back: its neighbour's number is gone until the next run.
    phone = await phones()
    await phone.steps(ISTANBUL, week)
    await phone.as_the_old_server_left_it()
    await phone.refile()
    await phone.steps(ISTANBUL, {3: 1303})
    await phone.undo()
    assert await phone.stored("steps", STEPS) == {0: 1001, 1: 1002, 2: 1003, 3: 1303, 4: 1005}
    await phone.refile()
    assert await phone.stored("steps", STEPS) == {**week, 3: 1303}

    # Today grows after the way back, so the number put back is no longer the last one.
    phone = await phones()
    # The run counts everybody on the server: what is left before this phone sends is not its own.
    others = (await phone.refile())["days_left"]
    await phone.steps(ISTANBUL, week)
    await phone.as_the_old_server_left_it()
    await phone.refile()
    await phone.undo()
    await phone.steps(ISTANBUL, {5: 1505})
    await phone.steps(ISTANBUL, {5: 1605, 6: 1006})
    done = await phone.refile()
    assert await phone.stored("steps", STEPS) == {**week, 5: 1605, 6: 1006}
    assert done["days_left"] == others
    assert (await phone.refile())["days_moved"] == 0


async def test_a_second_run_after_time_on_the_old_version_finds_every_day(phones) -> None:
    week = {n: 1000 + n for n in range(1, 6)}

    # Back and forward again on one day: today's total has replaced yesterday's.
    phone = await phones()
    await phone.steps(ISTANBUL, week)
    await phone.as_the_old_server_left_it()
    await phone.refile()
    await phone.steps(ISTANBUL, {5: 1105})
    await phone.steps_to_the_old_version(ISTANBUL, {5: 1205})
    assert await phone.stored("steps", STEPS) == {1: 1001, 2: 1002, 3: 1003, 4: 1205, 5: 1105}
    await phone.refile()
    assert await phone.stored("steps", STEPS) == {**week, 5: 1205}

    # Two days on the new version, the way back, two days on the old one.
    phone = await phones()
    await phone.steps(ISTANBUL, week)
    await phone.as_the_old_server_left_it()
    await phone.refile()
    await phone.steps(ISTANBUL, {5: 1105})
    await phone.steps(ISTANBUL, {5: 1205, 6: 1006})
    await phone.undo()
    await phone.steps_to_the_old_version(ISTANBUL, {6: 1106, 7: 1007})
    await phone.steps_to_the_old_version(ISTANBUL, {7: 1107, 8: 1008})
    await phone.refile()
    assert await phone.stored("steps", STEPS) == {
        **week, 5: 1205, 6: 1106, 7: 1107, 8: 1008,
    }  # fmt: skip


async def test_a_number_that_an_upload_without_a_day_also_holds_stays(phones) -> None:
    phone = await phones()
    await phone.steps(NEW_YORK, {1: 700, 2: 800}, named=False)
    await phone.steps(ISTANBUL, {3: 800, 4: 900})
    await phone.steps(ISTANBUL, {3: 850})
    stored = {1: 700, 2: 800, 3: 850, 4: 900}
    assert await phone.stored("steps", STEPS) == stored
    await phone.refile()
    assert await phone.stored("steps", STEPS) == stored


@pytest.mark.parametrize("seed", range(20))
async def test_no_total_is_lost_or_counted_twice_whatever_comes_between(phones, seed) -> None:
    chance = random.Random(seed)
    zones = [ISTANBUL, NEW_YORK, TOKYO, "UTC", "Pacific/Kiritimati", "Europe/London"]
    phone = await phones()
    zone, today, steps = chance.choice(zones), 3, 1000
    last_sent: dict[int, float] = {}

    async def some_uploads(send, trips: bool) -> None:
        nonlocal zone, today, steps
        for _ in range(chance.randint(1, 4)):
            if trips and chance.random() < 0.4:
                zone = chance.choice(zones)
            totals = {}
            for n in range(max(0, today - chance.randint(0, 5)), today + 1):
                steps += 1
                totals[n] = steps
            await send(zone, totals)
            last_sent.update(totals)
            today += chance.randint(0, 1)

    await some_uploads(phone.steps, trips=True)
    await phone.as_the_old_server_left_it()
    for _ in range(3):
        await phone.refile()
        assert await phone.stored("steps", STEPS) == last_sent
        await some_uploads(phone.steps, trips=True)
        assert await phone.stored("steps", STEPS) == last_sent
        await phone.undo()
        send = chance.choice([phone.steps, phone.steps_to_the_old_version])
        await some_uploads(send, trips=chance.random() < 0.5)
    await phone.refile()
    assert await phone.stored("steps", STEPS) == last_sent
    everything = await phone.everything()
    await phone.refile()
    assert await phone.everything() == everything


async def test_the_update_and_its_way_back_work_on_a_compressed_week(phones) -> None:
    phone = await phones()
    await phone.steps(NEW_YORK, {0: 1000})
    await phone.steps(ISTANBUL, {0: 2000})
    await phone.as_the_old_server_left_it()
    in_transaction = phone.db.transaction()
    await in_transaction.start()
    try:
        await phone.db.execute(
            "ALTER TABLE canonical_observations SET (timescaledb.compress, "
            "timescaledb.compress_segmentby = 'owner_id')"
        )
        for part in await phone.db.fetch(
            "SELECT DISTINCT tableoid::regclass::text AS name FROM canonical_observations "
            "WHERE owner_id = $1",
            phone.owner,
        ):
            await phone.db.execute(f"SELECT compress_chunk('{part['name']}')")
        states = (
            "SELECT numeric_value, status FROM canonical_observations "
            "WHERE owner_id = $1 ORDER BY numeric_value"
        )
        await phone.refile()
        assert [tuple(row) for row in await phone.db.fetch(states, phone.owner)] == [
            (1000, "superseded"),
            (2000, "active"),
        ]
        await phone.undo()
        assert {row["status"] for row in await phone.db.fetch(states, phone.owner)} == {"active"}
    finally:
        await in_transaction.rollback()


async def test_python_and_sql_name_the_same_day(phones) -> None:
    phone = await phones()
    midnight = datetime(2026, 5, 3, 21, tzinfo=UTC)
    for provenance, day in (
        ({"local_date": "2026-05-04"}, date(2026, 5, 4)),
        ({"local_date": "2026-05-04", "tz_offset_minutes": -240}, date(2026, 5, 4)),
        ({"tz_offset_minutes": 180}, date(2026, 5, 4)),
        ({"tz_offset_minutes": 179}, date(2026, 5, 3)),
        ({"local_date": None, "tz_offset_minutes": None}, None),
        ({}, None),
    ):
        assert day == await phone.db.fetchval(
            "SELECT day_total_date($1, $2::jsonb)", midnight, json.dumps(provenance)
        )


DELETIONS_COME_ON_V2 = pytest.mark.parametrize(
    "phones", ["/api/v2/apple/batch"], indirect=True, ids=["v2"]
)


@DELETIONS_COME_ON_V2
@pytest.mark.parametrize(
    ("metric", "table", "sample"),
    [
        ("heart_rate", "heart_rate", {"qty": 61, "unit": "count/min"}),
        ("heart_rate_variability", "hrv", {"qty": 45, "unit": "ms"}),
        ("blood_oxygen", "blood_oxygen", {"qty": 0.97, "unit": "%"}),
    ],
)
async def test_a_reading_that_comes_back_after_its_deletion_counts_again(
    phones, metric, table, sample
) -> None:
    phone = await phones()
    uid = str(uuid4())
    at = "2026-05-04T10:00:00Z"
    reading = {
        **sample, "uuid": uid, "date": at, "startDate": at, "endDate": at, "source": "Watch",
    }  # fmt: skip
    states = f"SELECT status FROM {table} WHERE owner_id = $1 ORDER BY status"

    async def state() -> list[str]:
        return [row["status"] for row in await phone.db.fetch(states, phone.owner)]

    await phone.send(metric, [reading])
    assert await state() == ["active"]
    await phone.send(metric, [], (uid,))
    assert await state() == ["superseded"]
    await phone.send(metric, [reading])
    assert await state() == ["active"]
    # Sent and deleted in one upload: the deletion counts.
    await phone.send(metric, [reading], (uid,))
    assert await state() == ["superseded"]


@DELETIONS_COME_ON_V2
async def test_a_reading_without_uuid_beside_a_deleted_one_is_no_error(phones) -> None:
    phone = await phones()
    uid = str(uuid4())
    at = "2026-05-04T10:00:00Z"
    reading = {
        "uuid": uid, "date": at, "startDate": at, "endDate": at,
        "qty": 61, "unit": "count/min", "source": "Watch",
    }  # fmt: skip
    await phone.send("heart_rate", [reading])
    await phone.send("heart_rate", [], (uid,))
    await phone.db.execute(
        "INSERT INTO heart_rate (time, device_id, owner_id, bpm, source_id) "
        "SELECT time, device_id, owner_id, 60, source_id FROM heart_rate WHERE owner_id = $1",
        phone.owner,
    )
    await phone.send("heart_rate", [reading])

    active = await phone.db.fetch(
        "SELECT bpm FROM heart_rate WHERE owner_id = $1 AND status = 'active'", phone.owner
    )
    assert [row["bpm"] for row in active] == [61]


async def test_the_move_leaves_other_tables_of_the_same_name_alone(phones) -> None:
    phone = await phones()
    names = ("sent_totals", "last_named", "stored_cells", "day_cells", "day_changes")
    await phone.steps(NEW_YORK, {n: 1000 + n for n in range(4)})
    await phone.steps(ISTANBUL, {n: 2000 + n for n in range(3, 7)})
    right = await phone.everything()
    await phone.as_the_old_server_left_it()
    try:
        for name in names:
            await phone.db.execute(f"CREATE TABLE public.{name} AS SELECT 'mine' AS note")
        await phone.refile()
        for name in names:
            assert await phone.db.fetchval(f"SELECT note FROM public.{name}") == "mine"  # noqa: S608
    finally:
        for name in names:
            await phone.db.execute(f"DROP TABLE IF EXISTS public.{name}")
    assert await phone.everything() == right
