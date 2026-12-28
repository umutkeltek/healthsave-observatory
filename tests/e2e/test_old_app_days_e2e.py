"""The days of an iPhone app that names no day (HealthSave up to 1.7.2).

Its totals are stored under the UTC date of the phone's midnight. East of London that is the
day before. Every answer shows them under the day of the phone, and the stored rows stay.
"""

from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path

import httpx
import pytest

from tests.e2e import test_day_totals_by_local_date_e2e as totals
from tests.e2e.test_day_totals_by_local_date_e2e import FIRST, ISTANBUL, NEW_YORK, TOKYO, _day

pytestmark = totals.pytestmark
phones = totals.phones

AUCKLAND = "Pacific/Auckland"
LOS_ANGELES = "America/Los_Angeles"

WALKED = {0: 4000, 1: 5000, 2: 6000}
MOVED = {0: 400, 1: 500, 2: 600}
BOARDS = [
    ("activity", "Daily Steps", "steps"),
    ("activity", "Daily Steps by Device", "value"),
    ("activity", "Active Calories Trend", "active_calories"),
]


async def _get(phone, path: str, **params):
    async with httpx.AsyncClient(base_url=totals.BASE_URL, timeout=60) as client:
        if path.startswith("/api/v2/"):
            params |= {"owner": str(phone.owner)}
            headers = {"X-API-Key": totals.API_KEY} if totals.API_KEY else {}
        else:
            headers = {"X-API-Key": phone.key}
        answer = await client.get(path, params=params, headers=headers)
    assert answer.status_code == 200, answer.text[:300]
    return answer.json()


def _by_day(rows, column: str) -> dict[int, float]:
    kept = [(row["date"], row[column]) for row in rows if row[column] is not None]
    days = [(date.fromisoformat(str(day)[:10]) - FIRST).days for day, _ in kept]
    assert len(set(days)) == len(days), kept
    return dict(sorted(zip(days, [value for _, value in kept], strict=True)))


async def _exported(phone, column: str, **params) -> dict[int, float]:
    rows = await _get(phone, "/api/v2/export", metric="daily_activity", **params)
    return _by_day(rows, column)


async def _board(phone, name: str, title: str, column: str) -> dict[int, float]:
    path = Path(__file__).parents[2] / f"deploy/grafana/dashboards/{name}.json"
    [panel] = [p for p in json.loads(path.read_text())["panels"] if p["title"] == title]
    sql = panel["targets"][0]["rawSql"].replace("$person", str(phone.owner))
    sql = sql.replace("IN ($device)", "IN (SELECT id FROM devices)")
    for column_name in ("da.date", "date"):
        sql = sql.replace(f"$__timeFilter({column_name})", "TRUE")
    rows = await phone.db.fetch(sql)
    return _by_day([{"date": row["time"], column: row[column]} for row in rows], column)


async def _check(
    phone, steps: dict[int, float], rings: dict[int, float], *, daily_answer: bool = True
) -> None:
    before = await phone.everything()
    first, last = _day(min(steps)).isoformat(), _day(max(steps)).isoformat()
    if daily_answer:
        assert await phone.shown() == steps
    for title, value in {
        "export": await _exported(phone, "steps"),
        "board": await _board(phone, *BOARDS[0]),
        "board by device": await _board(phone, *BOARDS[1]),
    }.items():
        assert value == steps, title
    assert await _exported(phone, "active_calories") == rings
    assert await _board(phone, *BOARDS[2]) == rings

    coverage = await _get(phone, "/api/apple/coverage")
    assert coverage["daily_activity"] == last
    status = (await _get(phone, "/api/apple/status"))["daily_activity"]
    assert (status["oldest"], status["newest"]) == (first, last)
    listed = await _get(phone, "/api/v2/export/metrics")
    [kept] = [entry for entry in listed if "daily_activity" in entry.values()]
    assert first in map(str, kept.values()) and last in map(str, kept.values())
    assert await phone.everything() == before


@pytest.mark.parametrize("zone", [ISTANBUL, TOKYO, "UTC", NEW_YORK, LOS_ANGELES, AUCKLAND])
async def test_a_day_is_shown_under_the_day_of_the_phone(phones, zone) -> None:
    phone = await phones()
    await phone.zone(zone)
    await phone.steps(zone, WALKED, named=False)
    await phone.rings(zone, MOVED, named=False)
    filed = {n - (zone in (ISTANBUL, TOKYO, AUCKLAND)): qty for n, qty in WALKED.items()}
    assert await phone.stored("steps", totals.STEPS) == filed

    await _check(phone, WALKED, MOVED)


@pytest.mark.parametrize(
    ("home", "zone"),
    [
        (TOKYO, NEW_YORK),
        (NEW_YORK, TOKYO),
        (AUCKLAND, LOS_ANGELES),
        (LOS_ANGELES, AUCKLAND),
        (ISTANBUL, LOS_ANGELES),
        (None, TOKYO),
        (None, NEW_YORK),
    ],
)
async def test_a_day_far_from_home_is_the_day_of_the_phone(phones, home, zone) -> None:
    phone = await phones()
    if home:
        await phone.zone(home)
    await phone.steps(zone, WALKED, named=False)
    await phone.rings(zone, MOVED, named=False)

    # The daily answer goes by the zone of the home, so it can be a day off here.
    await _check(phone, WALKED, MOVED, daily_answer=False)


@pytest.mark.parametrize(
    ("home", "zone"),
    [
        (AUCKLAND, AUCKLAND),
        (AUCKLAND, LOS_ANGELES),
        ("Pacific/Honolulu", "Pacific/Honolulu"),
        (TOKYO, NEW_YORK),
    ],
)
async def test_a_day_in_the_summer_of_new_zealand(phones, home, zone) -> None:
    phone = await phones()
    await phone.zone(home)
    january = {n - 110: qty for n, qty in WALKED.items()}
    await phone.steps(zone, january, named=False)
    await phone.rings(zone, {n - 110: qty for n, qty in MOVED.items()}, named=False)

    assert await _exported(phone, "steps") == january
    assert await _board(phone, *BOARDS[0]) == january


@pytest.mark.parametrize(
    ("zone", "home"), [(ISTANBUL, NEW_YORK), (TOKYO, ISTANBUL), (NEW_YORK, ISTANBUL)]
)
async def test_a_named_day_stays_where_it_is(phones, zone, home) -> None:
    phone = await phones()
    # The home says another zone than the phone: the day the phone named is the one that counts.
    await phone.zone(home)
    await phone.steps(zone, WALKED)
    await phone.rings(zone, MOVED)

    await _check(phone, WALKED, MOVED)


async def test_an_update_of_the_app_leaves_one_row_a_day(phones) -> None:
    phone = await phones()
    await phone.zone(ISTANBUL)
    await phone.steps(ISTANBUL, WALKED, named=False)
    await phone.rings(ISTANBUL, MOVED, named=False)
    await phone.steps(ISTANBUL, {2: 6500, 3: 7000})
    await phone.rings(ISTANBUL, {2: 650, 3: 700})

    await _check(phone, {**WALKED, 2: 6500, 3: 7000}, {**MOVED, 2: 650, 3: 700})


async def test_rings_of_a_day_without_steps_keep_their_own_day(phones) -> None:
    phone = await phones()
    await phone.zone(ISTANBUL)
    await phone.steps(ISTANBUL, {0: 4000, 1: 5000, 3: 7000}, named=False)
    await phone.rings(ISTANBUL, {**MOVED, 3: 700}, named=False)

    assert await _exported(phone, "active_calories") == {**MOVED, 3: 700}


async def test_named_rings_of_a_day_without_steps_stay(phones) -> None:
    phone = await phones()
    await phone.zone(ISTANBUL)
    await phone.steps(ISTANBUL, {0: 4000, 2: 6000})
    await phone.rings(ISTANBUL, MOVED)

    assert await _exported(phone, "active_calories") == MOVED


async def test_the_asked_days_are_days_of_the_phone(phones) -> None:
    phone = await phones()
    await phone.zone(TOKYO)
    await phone.steps(TOKYO, WALKED, named=False)
    first, second = _day(0).isoformat(), _day(1).isoformat()
    long_ago = (_day(0) - timedelta(days=1)).isoformat()

    assert await _exported(phone, "steps", **{"from": second}) == {1: 5000, 2: 6000}
    assert await _exported(phone, "steps", to=second) == {0: 4000, 1: 5000}
    assert await _exported(phone, "steps", **{"from": second}, to=second) == {1: 5000}
    assert await _exported(phone, "steps", to=long_ago) == {}
    newest = await _get(phone, "/api/v2/export", metric="daily_activity", limit=1)
    assert _by_day(newest, "steps") == {2: 6000}
    assert first not in {row["date"] for row in newest}
