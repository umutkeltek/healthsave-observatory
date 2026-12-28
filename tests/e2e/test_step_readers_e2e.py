"""The same walks recorded by two apps on one Android phone."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from contracts._base import DEFAULT_WORKSPACE_ID
from healthsave_mcp import tools
from healthsave_mcp.client import Config, ObservatoryClient, ObservatoryError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from storage.timescale.homeassistant import TimescaleHealthSnapshotRepository
from storage.timescale.observations import default_repository

from tests.e2e import test_android_numbers_e2e as android
from tests.e2e.test_android_numbers_e2e import SAMSUNG, _Person, _reading
from tests.e2e.test_android_two_phones_e2e import _delete, _second_phone
from tests.e2e.test_mcp_e2e import _ask, _mint

pytestmark = android.pytestmark
person = android.person


async def _reader(owner: _Person) -> ObservatoryClient:
    key = await _mint(f"e2e-reader-{owner.owner.hex[:8]}", "read", owner.owner)
    return ObservatoryClient(Config(android.BASE_URL, key))


async def _board(owner: _Person):
    path = Path(__file__).parents[2] / "deploy/grafana/dashboards/activity.json"
    panel = next(p for p in json.loads(path.read_text())["panels"] if p["title"] == "Daily Steps")
    sql = panel["targets"][0]["rawSql"].replace("$person", str(owner.owner))
    sql = sql.replace("IN ($device)", "IN (SELECT id FROM devices)")
    return await owner.rows(sql.replace("$__timeFilter(date)", "TRUE"))


async def _check(owner: _Person, client: ObservatoryClient, day, expected: int):
    before = await owner.everything()
    exported = await client.get("/api/v2/export", {"metric": "daily_activity"})
    daily = await owner.daily("activity.steps")
    summary = await tools.activity_summary(client, "last_7_days")
    today = await tools.today_vs_usual(client)
    trend = await tools.metric_trend(client, "activity.steps", "last_7_days")
    got = {
        "export": [row["steps"] for row in exported],
        "daily": [value for _, value in daily],
        "board": [value for _, value in await _board(owner)],
        "summary": [summary["totals"]["steps"]["total"]],
        "yesterday": [t["yesterday"] for t in today["totals"] if t["metric"] == "activity.steps"],
        "trend": [row.get("total") for row in trend["days"]],
    }
    assert got == dict.fromkeys(got, [expected])
    assert [row["date"] for row in trend["days"]] == [day.isoformat()]
    assert await owner.everything() == before


@pytest.mark.parametrize("zone, hour", [("UTC", 12), ("UTC", 1), ("Europe/Istanbul", 1)])
async def test_two_apps_report_the_same_walks(person: _Person, zone: str, hour: int):
    await person.save_zone(zone)
    day = (datetime.now(ZoneInfo(zone)) - timedelta(days=1)).replace(hour=hour, minute=0, second=0)
    later = day.replace(hour=14)
    await person.android("step_count", [_reading(day, 3000, "a"), _reading(later, 5000, "b")])
    await person.android("step_count", [_reading(day.replace(hour=13), 7600, "c")], app=SAMSUNG)
    client = await _reader(person)
    try:
        await _check(person, client, day.date(), 8000)
        await person.android("step_count", [_reading(later, 4000, "b")])
        await _check(person, client, day.date(), 7600)
        await _delete(person, "step_count", "c", only_from=day - timedelta(days=1))
        await _check(person, client, day.date(), 7000)
    finally:
        await client.aclose()


async def test_shared_steps_on_two_phones_today(person: _Person):
    await person.save_zone("UTC")
    now = datetime.now(UTC)
    at = now.replace(hour=0, minute=0, second=0, microsecond=0)
    await person.android("step_count", [_reading(at, 3000, "a"), _reading(now, 5000, "b")])
    await _second_phone(person).android(
        "step_count", [_reading(at, 3000, "c"), _reading(now, 4600, "d")]
    )
    engine = create_async_engine(android.DATABASE_URL.replace("postgresql:", "postgresql+asyncpg:"))
    client = await _reader(person)
    try:
        async with async_sessionmaker(engine)() as session:
            snapshot = await TimescaleHealthSnapshotRepository(person.owner).fetch_snapshot(session)
        assert snapshot.steps_today == 8000
        series = await client.get("/api/v2/metrics/activity.steps/series")
        assert len(series["points"]) == 3
        day = at.date().isoformat()
        assert series["day_totals"][day]["value"] == 8000
        streams = {point["stream_id"] for point in series["points"]}
        assert len(streams) == 2
        values = []
        for stream in streams:
            single = await client.get(
                "/api/v2/metrics/activity.steps/series", {"stream_id": stream}
            )
            assert single["points"]
            assert [p["value"] for p in single["points"]] == [
                p["value"] for p in series["points"] if p["stream_id"] == stream
            ]
            assert single["day_totals"][day]["stream_id"] == stream
            values.append(single["day_totals"][day]["value"])
        assert sorted(values) == [7600, 8000]
        _, _, [summary] = await _ask(
            client.config.api_key, [("activity_summary", {"period": "today"})]
        )
        assert summary["totals"]["steps"]["today_so_far"] == 8000
        assert await _board(person) == [(at.date(), 8000)]
    finally:
        await client.aclose()
        await engine.dispose()


async def test_read_key_sees_only_its_own_day_and_no_time_settings(person: _Person):
    other = _Person()
    await other.add()
    client = await _reader(person)
    try:
        at = (datetime.now(UTC) - timedelta(days=1)).replace(hour=12)
        for owner, steps in ((person, 4400), (other, 9300)):
            await owner.save_zone("Europe/Istanbul")
            await owner.android("step_count", [_reading(at, steps, "walk")])
        path = "/api/v2/metrics/activity.steps/series"
        series = await client.get(path)
        batch = await client.get("/api/v2/series", {"ids": "activity.steps,body.weight"})
        assert list(series["day_totals"]) == [at.date().isoformat()]
        assert series["day_totals"][at.date().isoformat()]["value"] == 4400
        assert batch["series"][0]["day_totals"] == series["day_totals"]
        local = datetime.fromisoformat(series["end"]).astimezone(ZoneInfo("Europe/Istanbul"))
        assert series["phone_today"] == local.date().isoformat()
        assert batch["series"][0]["phone_today"] == series["phone_today"]
        assert "phone_today" not in batch["series"][1]
        assert "day_totals" not in batch["series"][1]
        assert "Europe/Istanbul" not in json.dumps([series, batch])
        with pytest.raises(ObservatoryError, match="403"):
            await client.get(path, {"owner": str(other.owner)})
    finally:
        await client.aclose()
        await other.leave()


@pytest.mark.parametrize(
    ("wire", "metric", "total"),
    [
        ("distance_walking_running", "activity.distance_walking_running", 6000),
        ("flights_climbed", "activity.flights_climbed", 12),
        ("active_energy_burned", "activity.active_energy", 400),
        ("basal_energy_burned", "activity.basal_energy", 1400),
        ("apple_exercise_time", "activity.exercise_minutes", 60),
    ],
)
async def test_other_activity_days(person: _Person, wire: str, metric: str, total: int):
    await person.save_zone("UTC")
    at = (datetime.now(UTC) - timedelta(days=1)).replace(hour=12)
    await person.android(wire, [_reading(at, total, "a")])
    await person.android(wire, [_reading(at.replace(hour=13), total - 2, "b")], app=SAMSUNG)
    client = await _reader(person)
    try:
        assert await person.daily(metric) == [(2, total)]
        trend = await tools.metric_trend(client, metric, "last_7_days")
        assert trend["days"] == [{"date": at.date().isoformat(), "total": total}]
    finally:
        await client.aclose()


async def test_one_ring_keeps_its_days_before_switching_phones(person: _Person):
    from tests.e2e.test_android_and_iphone_e2e import _from_healthkit

    await person.save_zone("Europe/Istanbul")
    now = datetime.now(UTC)
    early = (now - timedelta(days=14)).replace(hour=10)
    late = (now - timedelta(days=2)).replace(hour=22)
    await person.iphone("step_count", _from_healthkit([_reading(early, 4400, "")], ids=True))
    await person.android("step_count", [_reading(late, 5200, "walk")])
    client = await _reader(person)
    try:
        trend = await tools.metric_trend(client, "activity.steps", "last_30_days")
        assert trend["days"] == [
            {"date": early.date().isoformat(), "total": 4400},
            {"date": (late.date() + timedelta(days=1)).isoformat(), "total": 5200},
        ]
    finally:
        await client.aclose()


async def test_full_phone_days_survive_the_raw_series_limit(person: _Person):
    await person.save_zone("UTC")
    now = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    days = [now - timedelta(days=n) for n in range(30, 0, -1)]
    await person.iphone(
        "step_count",
        [{"date": day.isoformat(), "qty": 6100} for day in days],
        source="HealthKit Statistics",
    )
    await person.iphone(
        "step_count",
        [
            {"date": (day + timedelta(minutes=480 + i)).isoformat(), "qty": 15}
            for day in days
            for i in range(400)
        ],
        source="Watch",
    )
    await person.android(
        "step_count",
        [_reading(day.replace(hour=16), 320, day.date().isoformat()) for day in days],
    )
    client = await _reader(person)
    try:
        path = "/api/v2/metrics/activity.steps/series"
        single = await client.get(path, {"range": "30d"})
        assert len(single["points"]) == 5000
        assert single["points"][0]["t"] > days[0].isoformat()
        today = await tools.today_vs_usual(client)
        assert today["totals"][0]["usual_full_day"]["median"] == 6100
        trend = await tools.metric_trend(client, "activity.steps", "last_30_days")
        assert trend["days"] == [{"date": day.date().isoformat(), "total": 6100} for day in days]
        batch = await client.get("/api/v2/series", {"ids": "activity.steps", "range": "30d"})
        daily = await client.get(
            "/api/v2/metrics/activity.steps/daily", {"range": "30d", "activity_totals": "true"}
        )
        assert daily["day_totals"] == single["day_totals"]
        assert batch["series"][0]["day_totals"] == single["day_totals"]
        assert list(single["day_totals"]) == [day.date().isoformat() for day in days]
        assert {d["value"] for d in single["day_totals"].values()} == {6100}
    finally:
        await client.aclose()


async def test_new_phone_fills_the_raw_window_without_erasing_the_old_one(person: _Person):
    await person.save_zone("UTC")
    now = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    days = [now - timedelta(days=n) for n in range(45, 0, -1)]
    await person.iphone(
        "step_count",
        [{"date": day.isoformat(), "qty": 6500} for day in days[:20]],
        source="HealthKit Statistics",
    )
    client = await _reader(person)
    try:
        path = "/api/v2/metrics/activity.steps/series"
        before = await client.get(path, {"range": "90d"})
        assert "day_totals" not in before and "phone_today" not in before
        for start in range(20, 45, 5):
            await person.android(
                "step_count",
                [
                    _reading(day + timedelta(minutes=480 + i), 20, f"{day.date()}-{i}")
                    for day in days[start : start + 5]
                    for i in range(400)
                ],
            )
        series = await client.get(path, {"range": "90d"})
        assert len(series["points"]) == 5000
        assert {p["value"] for p in series["points"]} == {20}
        totals = series["day_totals"]
        expected = [6500] * 20 + [8000] * 25
        assert [totals[day.date().isoformat()]["value"] for day in days] == expected
        trend = await tools.metric_trend(client, "activity.steps", "last_90_days")
        assert [row["total"] for row in trend["days"]] == expected
    finally:
        await client.aclose()


async def test_iphone_daily_totals_replace_walks_only_on_covered_dates(person: _Person):
    zone = ZoneInfo("Europe/Istanbul")
    await person.save_zone(zone.key)
    now = datetime.now(zone).replace(hour=0, minute=0, second=0, microsecond=0)
    days = [now - timedelta(days=n) for n in range(30, 0, -1)]
    await person.iphone(
        "step_count",
        [
            {
                "date": day.astimezone(UTC).isoformat(),
                "localDate": day.date().isoformat(),
                "aggregation": "day_total",
                "qty": 6300 if day == days[0] else 6010,
                "unit": "count",
            }
            for day in days
            if day != days[1]
        ],
        source="HealthKit Statistics",
    )
    await person.iphone(
        "step_count",
        [
            {"date": (day + timedelta(minutes=60 + i)).isoformat(), "qty": 25}
            for day in days
            for i in range(200)
        ],
        source="Watch",
    )
    client = await _reader(person)
    try:
        params = {"range": "30d"}
        series = await client.get("/api/v2/metrics/activity.steps/series", params)
        assert "day_totals" not in series
        assert len(series["points"]) == 5000
        daily = await client.get(
            "/api/v2/metrics/activity.steps/daily", {**params, "activity_totals": "true"}
        )
        assert daily["phone_today"] == now.date().isoformat()
        assert [daily["day_totals"][d.date().isoformat()]["value"] for d in days] == [
            6300,
            5000,
            *([6010] * 28),
        ]
    finally:
        await client.aclose()


async def test_a_day_total_without_readings_needs_the_full_read(person: _Person):
    """One phone made every reading, so its totals stand, unless a day has no readings."""
    await person.save_zone("UTC")
    noon = datetime.now(UTC).replace(hour=12, minute=0, second=0, microsecond=0)
    first, second = noon - timedelta(days=3), noon - timedelta(days=2)
    await person.android("step_count", [_reading(first, 500, "a"), _reading(second, 700, "b")])
    window = dict(
        owner_id=person.owner,
        workspace_id=DEFAULT_WORKSPACE_ID,
        metric_id="activity.steps",
        start=first.replace(hour=0),
        end=noon,
        time_zone="UTC",
    )
    engine = create_async_engine(android.DATABASE_URL.replace("postgresql:", "postgresql+asyncpg:"))
    try:
        async with async_sessionmaker(engine)() as session:
            phones = await default_repository.query_phone_days(
                session,
                owner_id=person.owner,
                metric_ids={"activity.steps"},
                start=window["start"],
                end=noon,
            )
            [(stream, days)] = phones["activity.steps"].items()
            assert days == {first.date(): 500, second.date(): 700}

            async def source(wanted: set):
                return await default_repository.sole_phone_source(
                    session, **window, stream_id=stream, days=wanted
                )

            assert await source(set(days)) is not None
            assert await source({*days, (noon - timedelta(days=1)).date()}) is None
            assert await source({first.date()}) is None
    finally:
        await engine.dispose()
