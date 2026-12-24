"""The numbers in Grafana and Home Assistant, from stored rows, on real Postgres.

Each test stores what a phone has sent and reads the shipped panels and the
Home Assistant values. Nothing stays in the database (see ``Screens``).
"""

from __future__ import annotations

import os
from datetime import UTC, datetime, time, timedelta
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest

pytestmark = [
    pytest.mark.e2e,
    pytest.mark.skipif(not os.getenv("E2E_DATABASE_URL"), reason="set E2E_DATABASE_URL to run e2e"),
]

HOUR = timedelta(hours=1)
DAY = timedelta(days=1)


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
    await screens.night(at - 8 * HOUR, 7.5, awake_ms=1_800_000)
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
    assert person.last_sleep_hours == 7.5


async def _ring(screens, zone: str, days_ago: int, calories: float) -> None:
    """An activity ring as the phone sends it: stored under the UTC date of its midnight."""
    home = ZoneInfo(zone)
    day = datetime.now(home).date() - days_ago * DAY
    start, end = (
        datetime.combine(edge, time(0), home).astimezone(UTC) for edge in (day, day + DAY)
    )
    await screens.add(
        "daily_activity",
        date=start.date(),
        device_id=await screens.device(),
        active_calories=calories,
    )
    await screens.add(
        "canonical_observations",
        id=uuid4(),
        metric_id="activity.active_energy",
        ontology_version="1",
        value_type="quantity",
        numeric_value=calories,
        interval_start=start,
        interval_end=end,
        source_id=uuid4(),
        provenance='{"source_plugin_id": "apple-health-healthsave"}',
        normalizer_id="apple_health",
        normalizer_version="1",
        dedup_key=str(start),
        aggregation_scope="owner_all_source_day_total",
    )


@pytest.mark.parametrize("zone", ["Pacific/Auckland", "UTC", "America/Los_Angeles"])
async def test_todays_ring_counts_in_every_zone_and_yesterdays_in_none(screens, zone) -> None:
    await screens.save_zone(zone)
    await _ring(screens, zone, 1, 408)
    assert (await screens.home_assistant())[0].active_calories is None

    await _ring(screens, zone, 0, 411)
    assert (await screens.home_assistant())[0].active_calories == 411
