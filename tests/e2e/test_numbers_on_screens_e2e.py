"""The numbers in Grafana and Home Assistant, from stored rows, on real Postgres.

Each test stores what a phone has sent and reads the shipped panels and the
Home Assistant values. Nothing stays in the database (see ``Screens``).
"""

from __future__ import annotations

import json
import os
import re
from datetime import UTC, datetime, time, timedelta
from pathlib import Path
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest

pytestmark = [
    pytest.mark.e2e,
    pytest.mark.skipif(not os.getenv("E2E_DATABASE_URL"), reason="set E2E_DATABASE_URL to run e2e"),
]

HOUR = timedelta(hours=1)
DAY = timedelta(days=1)


def _last_bed(at: datetime) -> datetime:
    """22:00 UTC before the last night that was over at 06:00."""
    evening = (at - 6 * HOUR).date() - DAY
    return datetime.combine(evening, time(22), UTC)


async def _send_everything(screens, at: datetime) -> None:
    watch = await screens.device()
    for table, values in (
        ("hrv", {"value_ms": 45.0}),
        ("blood_oxygen", {"spo2_pct": 97.0}),
        ("heart_rate", {"bpm": 58, "context": "resting"}),
    ):
        await screens.add(table, time=at, device_id=watch, source_id="Watch", **values)
    for name, value in (("recovery_score", 71.0), ("strain", 12.5)):
        await screens.add(
            "quantity_samples", time=at, device_id=watch, metric_name=name, value=value
        )
    await screens.night(_last_bed(at), 7.5, awake_ms=1_800_000)
    await screens.add(
        "daily_activity", date=at.date(), device_id=watch, source_id="Watch", active_calories=480
    )


async def test_home_assistant_has_no_number_when_the_last_one_is_old(screens) -> None:
    await screens.save_zone("UTC")
    now = datetime.now(UTC)
    await _send_everything(screens, now - 60 * DAY)

    person, sources = await screens.home_assistant()

    assert [
        person.hrv,
        person.blood_oxygen,
        person.resting_heart_rate,
        person.recovery_score,
        person.strain,
        person.last_sleep_hours,
        person.sleep_efficiency,
        person.active_calories,
    ] == [None] * 8
    assert sources == {}
    assert (await screens.panel("dashboards/healthsave-overview.json", "Avg HRV (7d)"))[0][
        "value"
    ] is None


async def test_home_assistant_still_shows_what_came_in_today(screens) -> None:
    await screens.save_zone("UTC")
    await _send_everything(screens, datetime.now(UTC) - timedelta(seconds=1))

    person, sources = await screens.home_assistant()

    assert (person.hrv, person.blood_oxygen, person.resting_heart_rate) == (45.0, 97.0, 58)
    assert (person.recovery_score, person.strain, person.active_calories) == (71, 12.5, 480)
    assert (person.last_sleep_hours, person.sleep_efficiency) == (7.5, 93.8)
    assert sources["Watch"].last_sleep_hours == 7.5


async def test_yesterdays_calories_are_not_todays(screens) -> None:
    await screens.save_zone("UTC")
    await _send_everything(screens, datetime.now(UTC) - DAY)

    person, _ = await screens.home_assistant()

    assert person.active_calories is None
    assert person.recovery_score == 71


async def _day_total(
    screens, zone: str, days_ago: int, column: str, value: float, *, named: bool
) -> None:
    """A day's total as the phone sends it: stored under the day it names.

    One that names no day is stored under the UTC date of its midnight.
    """
    home = ZoneInfo(zone)
    day = datetime.now(home).date() - days_ago * DAY
    start, end = (
        datetime.combine(edge, time(0), home).astimezone(UTC) for edge in (day, day + DAY)
    )
    await screens.add(
        "daily_activity",
        date=day if named else start.date(),
        device_id=await screens.device(),
        **{column: value},
    )
    metric = {"active_calories": "activity.active_energy", "steps": "activity.steps"}.get(column)
    if metric is None:
        return
    provenance = {"source_plugin_id": "apple-health-healthsave"}
    if named:
        provenance["local_date"] = day.isoformat()
    await screens.add(
        "canonical_observations",
        id=uuid4(),
        metric_id=metric,
        ontology_version="1",
        value_type="quantity",
        numeric_value=value,
        interval_start=start,
        interval_end=end,
        source_id=uuid4(),
        provenance=json.dumps(provenance),
        normalizer_id="apple_health",
        normalizer_version="1",
        dedup_key=str(start),
        aggregation_scope="owner_all_source_day_total",
    )


ZONES = pytest.mark.parametrize("zone", ["Pacific/Auckland", "UTC", "America/Los_Angeles"])
NAMED = pytest.mark.parametrize("named", [True, False], ids=["named", "unnamed"])


@NAMED
@ZONES
async def test_todays_ring_counts_in_every_zone_and_yesterdays_in_none(
    screens, zone, named
) -> None:
    await screens.save_zone(zone)
    await _day_total(screens, zone, 1, "active_calories", 408, named=named)
    assert (await screens.home_assistant())[0].active_calories is None

    await _day_total(screens, zone, 0, "active_calories", 411, named=named)
    assert (await screens.home_assistant())[0].active_calories == 411


@NAMED
@ZONES
async def test_steps_today_are_not_yesterdays(screens, zone, named) -> None:
    tile = ("dashboards/healthsave-overview.json", "Steps Today")
    await screens.save_zone(zone)
    await _day_total(screens, zone, 1, "steps", 9000, named=named)
    assert [row["value"] for row in await screens.panel(*tile)] == [0]

    await _day_total(screens, zone, 0, "steps", 120, named=named)
    assert [row["value"] for row in await screens.panel(*tile)] == [120]


@ZONES
async def test_stand_hours_today_are_not_yesterdays(screens, zone) -> None:
    tile = ("dashboards/activity.json", "Stand Hours Today")
    await screens.save_zone(zone)
    await _day_total(screens, zone, 1, "stand_hours", 14, named=True)
    assert await screens.panel(*tile) == []

    await _day_total(screens, zone, 0, "stand_hours", 2, named=True)
    assert [row["value"] for row in await screens.panel(*tile)] == [2]


async def test_without_a_saved_zone_the_newest_day_is_shown(screens) -> None:
    """It can be yesterday for the server when it is already today at home, or the reverse."""
    await _day_total(screens, "America/Los_Angeles", 0, "steps", 120, named=True)

    [tile] = await screens.panel("dashboards/healthsave-overview.json", "Steps Today")
    assert tile["value"] == 120


SLEEP_BARS = [
    ("dashboards/sleep.json", "Sleep Duration Trend", "hours"),
    ("dashboards/healthsave-overview.json", "Sleep Duration (14 Days)", "sleep_hours"),
    ("dashboards/sleep.json", "Sleep Duration by Device", "value"),
    ("dashboards/insights.json", "Sleep Duration: Apple Watch vs Whoop", "value"),
]


def _evening(zone: str, days_ago: int, hour: int, minute: int = 0) -> datetime:
    """A moment of the evening ``days_ago``; hours past 23 are after its midnight."""
    home = ZoneInfo(zone)
    day = datetime.now(home).date() - days_ago * DAY + (hour // 24) * DAY
    return datetime.combine(day, time(hour % 24, minute), home).astimezone(UTC)


def _midnight(zone: str, days_ago: int) -> datetime:
    return _evening(zone, days_ago, 0)


async def _bars(
    screens, dashboard: str, title: str, column: str, target: int = 0, end=None
) -> list:
    rows = await screens.panel(dashboard, title, target=target, end=end)
    return [(row["time"], float(row[column])) for row in rows]


@pytest.mark.parametrize("zone", ["UTC", "Pacific/Auckland", "America/Los_Angeles"])
async def test_every_night_is_one_bar_on_its_evening(screens, zone) -> None:
    """To bed before midnight, then after it: never two nights in one bar."""
    await screens.save_zone(zone)
    for back, hour, hours in ((5, 23, 7.0), (4, 24, 6.0), (3, 23, 8.0), (2, 25, 7.5)):
        await screens.night(_evening(zone, back, hour, 30), hours, deep_ms=3_600_000)
    expected = [(_midnight(zone, back), h) for back, h in ((5, 7.0), (4, 6.0), (3, 8.0), (2, 7.5))]

    for dashboard, title, column in SLEEP_BARS:
        assert await _bars(screens, dashboard, title, column) == expected, title
    correlation = ("dashboards/insights.json", "Recovery vs Sleep Duration Correlation")
    assert await _bars(screens, *correlation, "Sleep Hours", 1) == expected
    [average] = await screens.panel("dashboards/sleep.json", "Avg Sleep Duration (7d)")
    assert float(average["Avg Sleep (h)"]) == 7.125
    [deep] = await screens.panel("dashboards/sleep.json", "Avg Deep Sleep (7d)")
    assert float(deep["Avg Deep Sleep (h)"]) == 1.0


async def test_the_import_file_has_one_bar_for_each_night_without_the_settings_table(
    screens,
) -> None:
    for back, hour, hours in ((4, 23, 7.0), (3, 24, 6.0), (2, 23, 8.0)):
        await screens.night(_evening("UTC", back, hour, 30), hours)
    await screens._run("DROP TABLE pg_temp.observatory_settings")

    public = ("public/apple-health-observatory.json", "Sleep Duration", "sleep_hours")
    assert await _bars(screens, *public) == [
        (_midnight("UTC", back), h) for back, h in ((4, 7.0), (3, 6.0), (2, 8.0))
    ]


async def test_a_nap_is_not_a_night(screens) -> None:
    await screens.save_zone("UTC")
    await screens.night(_evening("UTC", 2, 22), 7.0)
    await screens.night(_evening("UTC", 1, 23), 6.0, awake_ms=1_440_000)
    await screens.night(_evening("UTC", 2, 14), 1.25)  # the afternoon before a night
    await screens.night(_evening("UTC", 1, 14), 40 / 60)

    for dashboard, title, column in SLEEP_BARS:
        assert await _bars(screens, dashboard, title, column) == [
            (_midnight("UTC", 2), 7.0),
            (_midnight("UTC", 1), 6.0),
        ], title
    [average] = await screens.panel("dashboards/sleep.json", "Avg Sleep Duration (7d)")
    assert float(average["Avg Sleep (h)"]) == 6.5


@pytest.mark.parametrize("zone", ["UTC", "Pacific/Auckland", "America/Los_Angeles"])
async def test_a_nap_of_this_afternoon_is_not_tonight(screens, zone) -> None:
    await screens.save_zone(zone)
    for back in (3, 2, 1):
        await screens.night(_evening(zone, back, 22), 7.5)
    await screens.night(_evening(zone, 0, 14), 1.5)

    tomorrow = datetime.now(UTC) + DAY
    for dashboard, title, column in SLEEP_BARS:
        assert await _bars(screens, dashboard, title, column, end=tomorrow) == [
            (_midnight(zone, back), 7.5) for back in (3, 2, 1)
        ], title
    [average] = await screens.panel("dashboards/sleep.json", "Avg Sleep Duration (7d)")
    assert float(average["Avg Sleep (h)"]) == 7.5


async def test_without_a_saved_zone_the_newest_night_is_not_held_back(screens) -> None:
    """A night in Tokyo begins and ends on one UTC date."""
    today = datetime.combine(datetime.now(UTC).date(), time(13), UTC)
    await screens.night(today, 7.5)

    tomorrow = datetime.now(UTC) + DAY
    for dashboard, title, column in SLEEP_BARS:
        shown = await _bars(screens, dashboard, title, column, end=tomorrow)
        assert shown == [(today - 13 * HOUR, 7.5)], title


async def test_an_impossible_night_does_not_replace_a_real_one(screens) -> None:
    await screens.save_zone("UTC")
    bed = _last_bed(datetime.now(UTC))
    await screens.night(bed, 8.0)
    await screens.night(bed - 9 * HOUR, 17.0, "Broken app")

    assert (await screens.home_assistant())[0].last_sleep_hours == 8.0
    assert await _bars(screens, *SLEEP_BARS[0]) == [(bed - 22 * HOUR, 8.0)]


async def test_home_assistant_shows_the_night_and_not_the_nap(screens) -> None:
    await screens.save_zone("UTC")
    bed = _last_bed(datetime.now(UTC))
    await screens.night(bed, 7.0, awake_ms=1_800_000)
    nap = bed + timedelta(hours=11, minutes=45)  # the next morning, 09:45
    await screens.night(nap, 1.25)
    await screens.night(nap + 6 * HOUR, 40 / 60)

    person, sources = await screens.home_assistant()

    assert (person.last_sleep_hours, person.sleep_efficiency) == (7.0, 93.3)
    assert sources["Watch"].last_sleep_hours == 7.0


async def test_of_two_sleep_apps_the_longer_night_counts(screens) -> None:
    await screens.save_zone("UTC")
    bed = _last_bed(datetime.now(UTC))
    await screens.night(bed, 7.0)
    await screens.night(bed + timedelta(minutes=10), 6.5, "Other app")

    person, sources = await screens.home_assistant()

    assert person.last_sleep_hours == 7.0
    assert {name: source.last_sleep_hours for name, source in sources.items()} == {
        "Watch": 7.0,
        "Other app": 6.5,
    }
    correlation = ("dashboards/insights.json", "Recovery vs Sleep Duration Correlation")
    assert await _bars(screens, *correlation, "Sleep Hours", 1) == [(bed - 22 * HOUR, 7.0)]


async def test_a_night_stored_in_pieces_is_one_night(screens) -> None:
    await screens.save_zone("UTC")
    bed = _last_bed(datetime.now(UTC))
    await screens.night(bed, 4.0)
    await screens.night(bed + 4 * HOUR, 3.0)
    await screens.night(bed + 5 * HOUR, 1.0)  # a part that is inside the row before it

    assert (await screens.home_assistant())[0].last_sleep_hours == 7.0
    for dashboard, title, column in SLEEP_BARS:
        assert await _bars(screens, dashboard, title, column) == [(bed - 22 * HOUR, 7.0)], title


GRAFANA = Path(__file__).resolve().parents[2] / "deploy" / "grafana"
DELETABLE = re.compile(
    r"FROM (?:heart_rate|hrv|blood_oxygen|body_temperature|sleep_sessions)\b",
)


async def _readings(screens, at: datetime, status: str, *, factor: float, source: str) -> None:
    watch = await screens.device()
    for table, column, value in (
        ("heart_rate", "bpm", 60),
        ("hrv", "value_ms", 40),
        ("blood_oxygen", "spo2_pct", 80),
        ("body_temperature", "temp_celsius", 30),
    ):
        await screens.add(
            table,
            time=at,
            device_id=watch,
            source_id=source,
            status=status,
            **{column: round(value * factor)},
        )
    await screens.night(
        _last_bed(at) - timedelta(minutes=5),
        6.0 * factor,
        awake_ms=round(1_200_000 * factor * factor),
        deep_ms=3_600_000 * factor,
        rem_ms=3_600_000 * factor,
        light_ms=14_400_000 * factor,
        respiratory_rate=12.0 * factor,
        status=status,
    )


@pytest.mark.parametrize(
    "dashboard",
    [
        "dashboards/healthsave-overview.json",
        "dashboards/heart.json",
        "dashboards/insights.json",
        "dashboards/sleep.json",
        "public/apple-health-observatory.json",
    ],
)
async def test_a_deleted_reading_counts_nowhere_in_grafana(screens, dashboard) -> None:
    """A deleted or replaced reading stays stored with the status ``superseded``."""
    await screens.save_zone("UTC")
    shown = [
        (panel["title"], number)
        for panel in json.loads((GRAFANA / dashboard).read_text())["panels"]
        for number, target in enumerate(panel.get("targets", []))
        if DELETABLE.search(target.get("rawSql", ""))
    ]
    assert shown

    async def numbers() -> dict:
        return {
            (title, number): await screens.panel(dashboard, title, target=number)
            for title, number in shown
        }

    now = datetime.now(UTC)
    at = now.replace(hour=3, minute=0, second=0, microsecond=0)
    at = at if at < now else at - DAY
    await _readings(screens, at, "active", factor=1.0, source="Watch")
    before = await numbers()
    assert all(before.values())
    await _readings(
        screens, at + timedelta(seconds=1), "superseded", factor=1.2, source="Old watch"
    )
    after = await numbers()

    assert [key for key in shown if before[key] != after[key]] == []


async def test_a_source_with_deleted_readings_only_is_not_offered(screens) -> None:
    at = datetime.now(UTC) - HOUR
    await _readings(screens, at, "active", factor=1.0, source="Watch")
    await _readings(screens, at, "superseded", factor=1.2, source="Old watch")

    variables = json.loads((GRAFANA / "dashboards/heart.json").read_text())["templating"]["list"]
    [query] = [variable["query"] for variable in variables if variable["name"] == "source"]
    query = query.replace("$__timeFilter(time)", f"time > '{at - DAY:%Y-%m-%dT%H:%M:%SZ}'")
    rows = await (await screens.session.connection()).exec_driver_sql(query)
    assert [row[0] for row in rows] == ["Watch"]


@pytest.mark.parametrize("zone", ["UTC", "Pacific/Auckland", "America/Los_Angeles"])
async def test_overnight_hrv_shows_the_night_of_the_person(screens, zone) -> None:
    await screens.save_zone(zone)
    watch = await screens.device()
    for hour, value in ((23, 41), (27, 42), (32, 43), (15, 91), (21, 92), (33, 93)):
        await screens.add(
            "hrv", time=_evening(zone, 3, hour), device_id=watch, value_ms=value, source_id="Watch"
        )

    rows = await screens.panel("dashboards/sleep.json", "Overnight HRV")

    assert [row["value_ms"] for row in rows] == [41, 42, 43]


@pytest.mark.parametrize("zone", ["UTC", "Pacific/Auckland", "America/Los_Angeles"])
async def test_this_months_workouts_start_with_the_persons_month(screens, zone) -> None:
    await screens.save_zone(zone)
    home = ZoneInfo(zone)
    first = datetime.combine(datetime.now(home).date().replace(day=1), time(0), home)
    for at, kcal in ((first, 100), (first + 13 * HOUR, 200), (first - HOUR / 2, 4000)):
        at = at.astimezone(UTC)
        await screens.add(
            "workouts",
            start_time=at,
            end_time=at + HOUR / 2,
            device_id=await screens.device(),
            sport_type="running",
            duration_ms=1_800_000,
            calories=kcal,
            source_id="Watch",
        )

    shown = [
        list((await screens.panel("dashboards/workouts.json", title))[0].values())
        for title in (
            "Total Workouts This Month",
            "Total Workout Minutes This Month",
            "Total Calories Burned (Workouts)",
        )
    ]

    assert shown == [[2], [60], [300]]


async def _run(screens, start, minutes, source, calories, **values) -> None:
    values.setdefault("avg_hr", 140.0)
    await screens.add(
        "workouts",
        id=round(calories),
        start_time=start,
        end_time=start + timedelta(minutes=minutes),
        device_id=await screens.device(source),
        sport_type="running",
        duration_ms=minutes * 60_000,
        calories=calories,
        distance_m=8_000.0,
        source_id=source,
        **values,
    )


RUN_PANELS = {
    "Workout Calendar": "duration_min",
    "Workout Duration Trend": "duration_min",
    "Calories per Workout": "calories",
    "Workout HR Zones": "avg_hr",
    "Workout Log": "calories",
    "Distance per Workout": "distance_km",
}


async def test_one_run_written_by_two_apps_counts_once(screens) -> None:
    await screens.save_zone("UTC")
    # Shortly after midnight the runs of this test would be in two months.
    start = datetime.now(UTC).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    await _run(screens, start, 40, "Apple Watch", 303)
    await _run(screens, start + timedelta(minutes=1), 41, "Strava", 310)
    end = start + DAY

    for title, column in RUN_PANELS.items():
        rows = await screens.panel("dashboards/workouts.json", title, start=start, end=end)
        assert len(rows) == 1, title
        assert float(rows[0][column]) in (40, 303, 140, 8), title
    [kinds] = await screens.panel(
        "dashboards/workouts.json", "Workout Type Distribution", start=start, end=end
    )
    assert kinds["value"] == 1
    month = [
        list((await screens.panel("dashboards/workouts.json", title))[0].values())[0]
        for title in (
            "Total Workouts This Month",
            "Total Workout Minutes This Month",
            "Total Calories Burned (Workouts)",
        )
    ]
    assert month == [1, 40, 303]
    # What each device recorded stays its own count.
    assert len(await screens.panel("dashboards/workouts.json", "Workouts by Device")) == 2


async def test_two_workouts_stay_two(screens) -> None:
    """One after the other with a short overlap, or two records of one source."""
    start = datetime.now(UTC) - 3 * DAY
    await _run(screens, start, 40, "Apple Watch", 303)
    await _run(screens, start + timedelta(minutes=35), 30, "Strava", 200)
    await _run(screens, start + DAY, 40, "Apple Watch", 301)
    await _run(screens, start + DAY + timedelta(minutes=5), 30, "Apple Watch", 100)

    rows = await screens.panel("dashboards/workouts.json", "Calories per Workout")

    assert [row["calories"] for row in rows] == [303, 200, 301, 100]


async def test_the_record_with_a_pulse_stands_for_the_run(screens) -> None:
    start = datetime.now(UTC) - 3 * DAY
    await _run(screens, start, 60, "Phone app", 310, avg_hr=None)
    await _run(screens, start, 58, "Chest strap", 303)

    rows = await screens.panel("dashboards/workouts.json", "Calories per Workout")

    assert [row["calories"] for row in rows] == [303]


@pytest.mark.parametrize("zone", ["UTC", "Pacific/Auckland", "America/Los_Angeles"])
async def test_the_30_day_averages_leave_today_out(screens, zone) -> None:
    await screens.save_zone(zone)
    watch = await screens.device()
    for days_ago in range(32):
        # Day 0 has just begun; day 31 is older than the 30 full days.
        value = {0: 5, 31: 90_000}.get(days_ago, 9_000)
        start = _midnight(zone, days_ago)
        await screens.add(
            "daily_activity",
            date=start.date(),
            device_id=watch,
            source_id="apple-health-healthsave",
            steps=value,
            active_minutes=value // 100,
        )
        for metric in ("activity.steps", "activity.exercise_minutes"):
            await screens.add(
                "canonical_observations",
                id=uuid4(),
                metric_id=metric,
                ontology_version="1",
                value_type="quantity",
                numeric_value=value,
                interval_start=start,
                interval_end=start + DAY,
                source_id=uuid4(),
                provenance='{"source_plugin_id": "apple-health-healthsave"}',
                normalizer_id="apple_health",
                normalizer_version="1",
                dedup_key=f"{metric}{start}",
                aggregation_scope="owner_all_source_day_total",
            )

    [steps] = await screens.panel("dashboards/activity.json", "Avg Daily Steps (30d)")
    [minutes] = await screens.panel("dashboards/activity.json", "Avg Active Minutes (30d)")

    assert (steps["value"], minutes["value"]) == (9_000, 90)


async def test_the_averages_work_for_a_source_that_sends_plain_dates(screens) -> None:
    await screens.save_zone("UTC")
    today = datetime.now(UTC).date()
    for days_ago, steps in ((0, 5), (1, 8_000), (2, 6_000)):
        await screens.add(
            "daily_activity",
            date=today - days_ago * DAY,
            device_id=await screens.device(),
            source_id="other",
            steps=steps,
        )

    [shown] = await screens.panel("dashboards/activity.json", "Avg Daily Steps (30d)")

    assert shown["value"] == 7_000


async def test_heart_rate_zones_show_time_and_not_readings(screens) -> None:
    watch = await screens.device()
    strap = await screens.device("Strap")
    start = datetime.now(UTC) - 2 * DAY
    readings = [(start + timedelta(minutes=5 * n), 70, watch, "Watch") for n in range(180)]
    sport = start + 15 * HOUR
    readings += [(sport + timedelta(seconds=5 * n), 150, watch, "Watch") for n in range(720)]
    # A strap on the same hour adds readings, not time.
    readings += [
        (sport + timedelta(seconds=5 * n + 2), 150, strap, "Strap") for n in range(0, 719, 2)
    ]
    # A single reading far from all others lasts ten minutes, not until the next.
    readings.append((sport + 9 * HOUR, 50, watch, "Watch"))
    for at, bpm, device, source in readings:
        await screens.add("heart_rate", time=at, device_id=device, source_id=source, bpm=bpm)

    rows = await screens.panel("dashboards/heart.json", "Heart Rate Zones Distribution")

    assert [(row["zone"], round(row["duration"] / 60)) for row in rows] == [
        ("Rest (<60)", 10),
        ("Normal (60-100)", 900),
        ("Hard (140-170)", 60),
    ]


@pytest.mark.parametrize(
    ("dashboard", "title", "expected"),
    [
        ("insights", "Sleep Performance by Device", 100),
        ("insights", "Sleep Efficiency by Device", 80),
        ("sleep", "Sleep Efficiency: Apple Watch vs Whoop", 80),
    ],
)
async def test_sleep_by_device_counts_nights_and_not_pieces(
    screens, dashboard, title, expected
) -> None:
    await screens.save_zone("UTC")
    evening = _evening("UTC", 3, 22)
    # Eight hours asleep in two pieces, two hours awake in the second; then a nap.
    await screens.night(evening, 4)
    await screens.night(evening + 4 * HOUR, 4, awake_ms=7_200_000)
    await screens.night(evening + 16 * HOUR, 0.6)

    rows = await screens.panel(f"dashboards/{dashboard}.json", title)

    assert [(row["metric"], round(row["value"])) for row in rows] == [("Watch", expected)]
