"""A home whose devices sent single walks and never a day's total.

Two walks of 3,001 steps on one day are 6,002 steps, on every page and in every answer.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from healthsave_mcp import tools

from tests.e2e import test_android_numbers_e2e as android
from tests.e2e.test_android_numbers_e2e import _Person, _reading
from tests.e2e.test_step_readers_e2e import _reader

pytestmark = android.pytestmark
person = android.person

STEPS = "/api/v2/metrics/activity.steps/series"
WALK = 3001


def _walk(at: datetime, steps: float = WALK) -> dict:
    return {
        "date": at.astimezone(UTC).isoformat(),
        "endDate": (at + timedelta(minutes=30)).astimezone(UTC).isoformat(),
        "qty": steps,
        "unit": "count",
    }


def _days(zone: str, count: int) -> list[datetime]:
    """The finished days before today at noon of that place, the oldest first."""
    noon = datetime.now(ZoneInfo(zone)).replace(hour=12, minute=0, second=0, microsecond=0)
    return [noon - timedelta(days=n) for n in range(count, 0, -1)]


@pytest.mark.parametrize("zone", ["UTC", "America/New_York", "Pacific/Auckland"])
async def test_two_walks_are_one_day_in_every_answer(person: _Person, zone: str):
    await person.save_zone(zone)
    days = _days(zone, 5)
    # The first walk starts at 01:00: before the hour at which this person's day begins,
    # and still on this date for a total that counts from midnight.
    walks = [at for day in days for at in (day.replace(hour=1), day)]
    await person.iphone("step_count", [_walk(at) for at in walks], source="Watch")
    client = await _reader(person)
    try:
        expected = {day.date().isoformat(): 2 * WALK for day in days}
        params = {"range": "30d"}
        single = await client.get(STEPS, params)
        batch = await client.get("/api/v2/series", {**params, "ids": "activity.steps,body.weight"})
        daily = await client.get(
            "/api/v2/metrics/activity.steps/daily", {**params, "activity_totals": "true"}
        )
        assert len(single["points"]) == 10
        for item in (single, batch["series"][0], daily):
            assert {day: total["value"] for day, total in item["day_totals"].items()} == expected
            assert item["day_totals"] == daily["day_totals"]
            assert item["phone_today"] == daily["phone_today"]
        assert "day_totals" not in batch["series"][1]

        summary = await tools.activity_summary(client, "last_7_days")
        assert summary["totals"]["steps"]["total"] == 10 * WALK
        assert summary["totals"]["steps"]["per_day"]["mean"] == 2 * WALK
        trend = await tools.metric_trend(client, "activity.steps", "last_7_days")
        assert {row["date"]: row["total"] for row in trend["days"]} == expected
        today = await tools.today_vs_usual(client)
        assert [t["yesterday"] for t in today["totals"] if t["metric"] == "activity.steps"] == [
            2 * WALK
        ]
    finally:
        await client.aclose()


async def test_the_largest_device_counts_and_two_are_never_added(person: _Person):
    await person.save_zone("UTC")
    first, second = _days("UTC", 2)
    await person.iphone("step_count", [_walk(first, 4000), _walk(second, 1000)], source="Watch")
    await person.iphone("step_count", [_walk(first, 3000), _walk(second, 2500)], source="Phone")
    client = await _reader(person)
    try:
        totals = (await client.get(STEPS))["day_totals"]
        assert [total["value"] for total in totals.values()] == [4000, 2500]
        streams = {total["stream_id"] for total in totals.values()}
        assert len(streams) == 2
        for stream in streams:
            own = await client.get(STEPS, {"stream_id": stream})
            assert len(own["points"]) == 2
            assert {total["stream_id"] for total in own["day_totals"].values()} == {stream}
    finally:
        await client.aclose()


async def test_walks_of_an_iphone_beside_an_android_phone_count_from_midnight(person: _Person):
    """This person's day begins at 04:00; a day's total still begins at midnight."""
    await person.save_zone("UTC")
    first, second = _days("UTC", 2)
    await person.iphone(
        "step_count", [_walk(second.replace(hour=1)), _walk(second)], source="Watch"
    )
    await person.android("step_count", [_reading(first, 500, "a"), _reading(second, 700, "b")])
    client = await _reader(person)
    try:
        series = await client.get(STEPS)
        daily = await client.get(
            "/api/v2/metrics/activity.steps/daily", {"range": "7d", "activity_totals": "true"}
        )
        assert [total["value"] for total in series["day_totals"].values()] == [500, 2 * WALK]
        assert series["day_totals"] == daily["day_totals"]
    finally:
        await client.aclose()
