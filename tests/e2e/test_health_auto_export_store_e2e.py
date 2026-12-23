"""What the database holds after requests of the app Health Auto Export.

Every test has a person of its own and takes its writes back at the end.
Skipped unless ``E2E_DATABASE_URL`` is set (``make e2e``).
"""

from __future__ import annotations

import asyncio
import os
from datetime import UTC, date, datetime, timedelta
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest
from contracts._base import Provenance
from contracts.analytical_time import AnalyticalTime, analytical_day, day_total_day
from normalization import normalize_apple_batch
from normalization.health_auto_export import map_body
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from storage.timescale import health_auto_export as store
from storage.timescale.homeassistant import TimescaleHealthSnapshotRepository
from storage.timescale.messages import default_repository as messages
from storage.timescale.observations import default_repository
from storage.timescale.observatory_settings import default_repository as observatory_settings

DATABASE_URL = os.getenv("E2E_DATABASE_URL")

pytestmark = [
    pytest.mark.e2e,
    pytest.mark.skipif(not DATABASE_URL, reason="set E2E_DATABASE_URL (see `make e2e`)"),
]

HOME = AnalyticalTime("UTC", 240)


class Person:
    def __init__(self, session: AsyncSession) -> None:
        self.session, self.owner = session, uuid4()

    async def hae(self, *metrics, grouping="days", workouts=(), config=HOME):
        body = {"data": {"metrics": list(metrics), "workouts": list(workouts)}}
        mapped = map_body(body, grouping=grouping, config=config)
        stored = await store.store(
            self.session, owner_id=self.owner, mapped=mapped, body=body, sdk_version="1"
        )
        return stored, mapped.left_out

    async def healthsave(self, wire, *samples, total=False):
        scope = {"aggregation": "day_total"} if total else {}
        payload = {
            "metric": wire,
            "samples": [
                {"source": "Apple Watch", "uuid": str(uuid4()), **s, **scope} for s in samples
            ],
        }
        result = normalize_apple_batch(
            payload,
            owner_id=self.owner,
            source_id=store.HEALTHSAVE_SOURCE_ID,
            provenance=Provenance(
                source_plugin_id="apple-healthkit-ios",
                sdk_version="1",
                captured_at=datetime.now(UTC),
            ),
        )
        assert result.observations, result
        await default_repository.insert_many(self.session, result.observations)

    async def ask(self, sql, **params):
        result = await self.session.execute(text(sql), {"owner": str(self.owner), **params})
        return [tuple(row) for row in result]

    async def active(self, metric_id, *, totals=False):
        scope = "AND aggregation_scope = 'owner_all_source_day_total'" if totals else ""
        return await self.ask(
            "SELECT interval_start, numeric_value FROM canonical_observations"
            f" WHERE owner_id = :owner AND metric_id = :metric AND status = 'active' {scope}"
            " ORDER BY interval_start",
            metric=metric_id,
        )

    async def days(self, column="steps"):
        return dict(
            await self.ask(
                f"SELECT date, {column} FROM daily_activity WHERE owner_id = :owner ORDER BY date"
            )
        )


def with_person(scenario):
    async def run():
        engine = create_async_engine(
            DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://", 1)
        )
        try:
            async with AsyncSession(engine) as session:
                await scenario(Person(session))
                await session.rollback()
        finally:
            await engine.dispose()

    asyncio.run(run())


def metric(name, units, *rows):
    return {"name": name, "units": units, "data": list(rows)}


def steps(*rows, zone="+0300"):
    return metric(
        "step_count",
        "count",
        *({"date": f"2026-11-{when} {zone}", "qty": qty} for when, qty in rows),
    )


def test_noon_then_night_then_the_same_again_ends_as_the_night_once():
    async def scenario(me):
        for value in (4000, 9000, 9000):
            assert (await me.hae(steps(("03 00:00:00", value)))) == (1, [])
        assert [value for _, value in await me.active("activity.steps")] == [9000]
        assert await me.days() == {date(2026, 11, 3): 9000}

    with_person(scenario)


def test_the_order_of_the_days_does_not_matter():
    async def scenario(me):
        await me.hae(steps(("04 00:00:00", 400), ("03 00:00:00", 300)))
        await me.hae(steps(("02 00:00:00", 200)))
        await me.hae(steps(("04 00:00:00", 450), ("02 00:00:00", 200)))
        assert await me.days() == {
            date(2026, 11, 2): 200,
            date(2026, 11, 3): 300,
            date(2026, 11, 4): 450,
        }

    with_person(scenario)


def test_hours_add_up_and_never_pass_for_a_day():
    async def scenario(me):
        await me.hae(steps(("03 00:00:00", 40)), grouping=None)
        await me.hae(steps(("03 08:00:00", 900), ("03 09:00:00", 1100)), grouping="hours")
        await me.hae(steps(("03 00:00:00", 40), ("03 09:00:00", 1200)), grouping="hours")
        assert [value for _, value in await me.active("activity.steps", totals=True)] == [2140]
        assert await me.days() == {date(2026, 11, 3): 2140}

    with_person(scenario)


def test_a_day_total_and_its_hours_are_one_day():
    async def scenario(me):
        await me.hae(steps(("03 08:00:00", 900), ("03 09:00:00", 1100)), grouping="hours")
        await me.hae(steps(("03 00:00:00", 5000)))
        assert await me.days() == {date(2026, 11, 3): 5000}
        await me.hae(steps(("03 08:00:00", 900)), grouping="hours")
        assert await me.days() == {date(2026, 11, 3): 5000}

    with_person(scenario)


def test_a_watch_and_a_phone_are_not_added_together():
    async def scenario(me):
        def record(hour, qty, source):
            return {
                "date": f"2026-11-03 {hour}:00:00 +0300",
                "start": f"2026-11-03 {hour}:00:00 +0300",
                "end": f"2026-11-03 {hour}:30:00 +0300",
                "qty": qty,
                "source": source,
            }

        await me.hae(
            metric(
                "step_count",
                "count",
                record("08", 1000, "Watch"),
                record("10", 500, "Watch"),
                record("08", 900, "Phone"),
                record("20", 300, "Phone"),
            ),
            grouping="none",
        )
        assert await me.days() == {date(2026, 11, 3): 1800}

    with_person(scenario)


@pytest.mark.parametrize("zone", ["+0300", "-0800"])
@pytest.mark.parametrize("boundary", [240, 0])
def test_a_day_lands_on_the_phones_date(zone, boundary):
    async def scenario(me):
        home = AnalyticalTime("UTC", boundary)
        when = f"2026-11-03 00:00:00 {zone}"
        await me.hae(
            steps(("03 00:00:00", 700), zone=zone),
            metric("heart_rate_variability", "ms", {"date": when, "qty": 50}),
            config=home,
        )
        [(total, _)] = await me.active("activity.steps", totals=True)
        assert day_total_day(total, home) == date(2026, 11, 3)
        [(hrv, _)] = await me.active("vital.hrv_sdnn")
        assert analytical_day(hrv, home) == date(2026, 11, 3)
        assert await me.days() == {date(2026, 11, 3): 700}

    with_person(scenario)


@pytest.mark.parametrize("healthsave_first", [True, False])
def test_both_apps_give_one_number_and_it_is_healthsaves(healthsave_first):
    async def scenario(me):
        async def theirs():
            sample = {"date": "2026-11-02T21:00:00Z", "qty": 8000, "unit": "count"}
            await me.healthsave("step_count", sample, total=True)

        if healthsave_first:
            await theirs()
        stored, left_out = await me.hae(steps(("03 00:00:00", 8100), ("04 00:00:00", 500)))
        if healthsave_first:
            assert stored == 1
            assert left_out == [
                {"name": "step_count", "count": 1, "reason": store.WHY_HEALTHSAVE_HAS_IT}
            ]
        else:
            await theirs()
        assert [value for _, value in await me.active("activity.steps")] == [8000, 500]
        assert await me.days() == {date(2026, 11, 4): 500}

    with_person(scenario)


@pytest.mark.parametrize("healthsave_first", [True, False])
def test_heart_rate_of_both_apps_is_healthsaves_for_that_day(healthsave_first):
    async def scenario(me):
        async def theirs():
            sample = {"date": "2026-11-03T09:00:00Z", "qty": 61, "unit": "count/min"}
            await me.healthsave("heart_rate", sample)

        def row(day):
            return {"date": f"2026-11-{day} 12:00:00 +0300", "Min": 60, "Avg": 70, "Max": 80}

        if healthsave_first:
            await theirs()
        await me.hae(metric("heart_rate", "count/min", row("03"), row("04")), grouping="hours")
        if not healthsave_first:
            await theirs()
        assert [value for _, value in await me.active("vital.heart_rate")] == [61, 70]
        assert await me.ask("SELECT bpm FROM heart_rate WHERE owner_id = :owner") == [(70,)]

    with_person(scenario)


def night(day, core=4.0, deep=1.0):
    before = date(2026, 11, day) - timedelta(days=1)
    return {
        "date": f"2026-11-{day:02} 00:00:00 +0300",
        "sleepStart": f"{before} 23:00:00 +0300",
        "sleepEnd": f"2026-11-{day:02} 06:30:00 +0300",
        "inBedStart": f"{before} 23:00:00 +0300",
        "inBedEnd": f"2026-11-{day:02} 06:30:00 +0300",
        "core": core,
        "deep": deep,
        "rem": 2.0,
        "awake": 0.5,
        "asleep": 0,
        "totalSleep": core + deep + 2.0,
        "inBed": 0,
        "source": "Watch",
    }


SLEEP_SQL = (
    "SELECT total_duration_ms / 3600000.0, deep_ms / 3600000.0, awake_ms / 3600000.0"
    " FROM sleep_sessions WHERE owner_id = :owner ORDER BY start_time"
)


async def slept(me):
    return [tuple(round(float(value), 2) for value in row) for row in await me.ask(SLEEP_SQL)]


def test_a_night_of_sums_sent_twice_is_one_night_with_the_later_numbers():
    async def scenario(me):
        await me.hae(metric("sleep_analysis", "hr", night(3)))
        await me.hae(metric("sleep_analysis", "hr", night(3, core=3.5, deep=1.5), night(4)))
        assert await slept(me) == [(7.0, 1.5, 0.5), (7.0, 1.0, 0.5)]

    with_person(scenario)


def stage(start, end, value):
    return {
        "startDate": f"2026-11-{start}:00 +0300",
        "endDate": f"2026-11-{end}:00 +0300",
        "date": f"2026-11-{start}:00 +0300",
        "value": value,
        "qty": 1,
        "source": "Watch",
    }


def test_single_stages_replace_the_sums_of_the_night():
    async def scenario(me):
        await me.hae(metric("sleep_analysis", "hr", night(3)))
        stages = metric(
            "sleep_analysis",
            "hr",
            stage("02 23:00", "03 03:00", "Core"),
            stage("03 03:00", "03 05:00", "Deep"),
            stage("03 05:00", "03 05:30", "Awake"),
        )
        for _ in range(2):
            await me.hae(stages, grouping="none")
            assert await slept(me) == [(6.0, 2.0, 0.5)]
        await me.hae(metric("sleep_analysis", "hr", night(3)))
        assert await slept(me) == [(6.0, 2.0, 0.5)]

    with_person(scenario)


@pytest.mark.parametrize("healthsave_first", [True, False])
def test_a_night_both_apps_have_is_healthsaves(healthsave_first):
    async def scenario(me):
        async def theirs():
            sample = {
                "startDate": "2026-11-02T20:10:00Z",
                "endDate": "2026-11-03T03:00:00Z",
                "date": "2026-11-02T20:10:00Z",
                "value": "Core",
            }
            await me.healthsave("sleep_analysis", sample)

        if healthsave_first:
            await theirs()
        await me.hae(metric("sleep_analysis", "hr", night(3), night(4)))
        if not healthsave_first:
            await theirs()
        assert await slept(me) == [(7.0, 1.0, 0.5)]

    with_person(scenario)


def test_a_workout_is_kept_once_and_healthsaves_copy_wins():
    async def scenario(me):
        workout = {
            "id": "A1",
            "name": "Outdoor Run",
            "start": "2026-11-03 08:00:00 +0300",
            "end": "2026-11-03 08:45:00 +0300",
            "duration": 2700,
            "distance": {"qty": 7.2, "units": "km"},
            "activeEnergyBurned": {"qty": 410, "units": "kcal"},
            "avgHeartRate": {"qty": 142, "units": "bpm"},
        }
        for _ in range(2):
            await me.hae(workouts=[workout])
        rows = "SELECT distance_m, avg_hr, calories FROM workouts WHERE owner_id = :owner"
        assert [tuple(map(float, row)) for row in await me.ask(rows)] == [(7200, 142, 410)]
        await me.healthsave(
            "workouts",
            {"name": "Running", "start": "2026-11-03T05:00:00Z", "end": "2026-11-03T05:45:00Z"},
        )
        assert await me.ask(rows) == []
        assert len(await me.active("workout.session")) == 1

    with_person(scenario)


def test_both_temperatures_and_the_stand_hours_keep_their_places():
    async def scenario(me):
        await me.hae(
            metric("body_temperature", "degC", {"date": "2026-11-03 00:00:00 +0300", "qty": 36.8}),
            metric(
                "apple_sleeping_wrist_temperature",
                "degC",
                {"date": "2026-11-04 00:00:00 +0300", "qty": 35.1},
            ),
            metric("apple_stand_hour", "count", {"date": "2026-11-03 00:00:00 +0300", "qty": 11}),
            steps(("03 00:00:00", 100)),
        )
        sql = "SELECT temp_celsius FROM body_temperature WHERE owner_id = :owner ORDER BY time"
        assert [float(value) for (value,) in await me.ask(sql)] == [36.8, 35.1]
        assert await me.days("stand_hours") == {date(2026, 11, 3): 11}
        assert await me.days() == {date(2026, 11, 3): 100}

    with_person(scenario)


def test_an_hour_sent_again_from_another_zone_is_the_same_hour():
    async def scenario(me):
        await me.hae(steps(("03 23:00:00", 500)), grouping="hours")
        await me.hae(steps(("03 12:00:00", 500), zone="-0800"), grouping="hours")
        assert sum((await me.days()).values()) == 500

    with_person(scenario)


def test_a_change_in_healthsaves_rows_leaves_people_without_this_app_alone():
    async def scenario(me):
        now = datetime(2026, 11, 3, 9, tzinfo=UTC).isoformat()
        await me.healthsave("heart_rate", {"date": now, "qty": 61, "unit": "count/min"})
        assert [value for _, value in await me.active("vital.heart_rate")] == [61]

    with_person(scenario)


@pytest.mark.parametrize(
    "zone",
    ["America/Los_Angeles", "Europe/Istanbul", "Asia/Kolkata", "Pacific/Auckland", "Pacific/Apia"],
)
def test_home_assistant_shows_todays_steps_and_never_yesterdays(zone):
    async def scenario(me):
        await observatory_settings.update(
            me.session, time_zone=zone, day_boundary_minutes=240, owner_id=me.owner
        )
        home = AnalyticalTime(zone, 240)
        now = datetime.now(ZoneInfo(zone))
        midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
        snapshots = TimescaleHealthSnapshotRepository(owner_id=me.owner)

        def day(back, value):
            at = midnight - timedelta(days=back)
            return metric(
                "step_count", "count", {"date": f"{at:%Y-%m-%d %H:%M:%S %z}", "qty": value}
            )

        async def shown():
            per_source = await snapshots.fetch_snapshots_by_source(me.session)
            everyone = (await snapshots.fetch_snapshot(me.session)).steps_today
            return everyone, [source.steps_today for source in per_source if source.steps_today]

        await me.hae(day(1, 9000), config=home)
        assert await shown() == (None, [])
        await me.hae(day(1, 9000), day(0, 1200), config=home)
        assert await shown() == (1200, [1200])
        assert await me.days() == {
            now.date() - timedelta(days=1): 9000,
            now.date(): 1200,
        }

    with_person(scenario)


def test_a_request_moves_the_moment_the_reminder_counts_from():
    async def scenario(me):
        assert await messages.last_other_app_send(me.session, owner_id=me.owner) is None
        await me.hae(steps(("03 00:00:00", 100)))
        sent = await messages.last_other_app_send(me.session, owner_id=me.owner)
        assert sent.name == "Health Auto Export"
        assert abs(datetime.now(UTC) - sent.at) < timedelta(minutes=1)
        assert await messages.last_phone_send(me.session, owner_id=me.owner) is None

    with_person(scenario)


def _stages(day, *, two_devices):
    """The night that ends on ``day``: 7 h asleep, 2 h of them deep, 1 h awake."""
    midnight = datetime(2026, 11, day)

    def row(start, end, value, source="Watch"):
        at = [f"{midnight + timedelta(minutes=m)} +0300" for m in (start, end)]
        return {"startDate": at[0], "endDate": at[1], "value": value, "qty": 1, "source": source}

    rows = [
        row(-120, 0, "Core"),
        row(0, 120, "Deep"),
        row(120, 180, "Awake"),
        row(180, 360, "REM"),
    ]
    return rows + ([row(10, 360, "Asleep", "Other")] if two_devices else [])


@pytest.mark.parametrize("two_devices", [False, True])
def test_older_nights_stay_as_they_were_when_new_ones_arrive(two_devices):
    async def scenario(me):
        for today in range(3, 8):
            since = str(datetime(2026, 11, today - 1))
            sent = [
                row
                for day in range(2, today + 1)
                for row in _stages(day, two_devices=two_devices)
                if row["startDate"] >= since
            ]
            await me.hae(metric("sleep_analysis", "hr", *sent), grouping="none")
            nights = await slept(me)
            assert nights[-(today - 2) :] == [(7.0, 2.0, 1.0)] * (today - 2), (today, nights)

    with_person(scenario)


FAR_ZONES = {
    "+1300": timedelta(hours=13),
    "+1400": timedelta(hours=14),
    "-1000": timedelta(hours=-10),
}


@pytest.mark.parametrize("zone", FAR_ZONES)
@pytest.mark.parametrize("healthsave_first", [True, False])
def test_far_from_greenwich_healthsave_takes_its_own_day_only(zone, healthsave_first):
    async def scenario(me):
        async def theirs():
            midnight = datetime(2026, 11, 3, tzinfo=UTC) - FAR_ZONES[zone]
            sample = {"date": midnight.isoformat(), "qty": 8000, "unit": "count"}
            await me.healthsave("step_count", sample, total=True)

        if healthsave_first:
            await theirs()
        days = [("02 00:00:00", 7000), ("03 00:00:00", 8100), ("04 00:00:00", 500)]
        await me.hae(steps(*days, zone=zone))
        if not healthsave_first:
            await theirs()
        assert [value for _, value in await me.active("activity.steps")] == [7000, 8000, 500]

    with_person(scenario)


def test_both_apps_opening_a_new_week_do_not_wait_for_each_other():
    """The first row of a week makes the database lock the table. Nothing is
    committed, so the week is new again in the next run."""

    async def run():
        engine = create_async_engine(
            DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://", 1)
        )
        try:
            async with AsyncSession(engine) as one, AsyncSession(engine) as two:
                other_app, healthsave = Person(one), Person(two)
                healthsave.owner = other_app.owner
                await store.lock_owner(one, other_app.owner, shared=False)
                sample = {"date": "1997-03-05T21:00:00Z", "qty": 8000, "unit": "count"}
                sending = asyncio.create_task(
                    healthsave.healthsave("step_count", sample, total=True)
                )
                await asyncio.sleep(0.5)
                assert not sending.done()
                row = {"date": "1997-03-06 00:00:00 +0300", "qty": 7000}
                await asyncio.wait_for(other_app.hae(metric("step_count", "count", row)), 20)
                await one.rollback()
                await asyncio.wait_for(sending, 20)
                await two.rollback()
        finally:
            await engine.dispose()

    asyncio.run(run())
