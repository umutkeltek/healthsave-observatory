"""One person with an iPhone and an Android phone, and what the pages then show.

A ring's app has the same name on both phones, and the older tables tell sources apart by
that name only. There the server leaves every row as versions before 1.9.7 wrote it.
"""

from __future__ import annotations

import json
import re
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from uuid import uuid4

import pytest

from tests.e2e.test_android_numbers_e2e import (
    NIGHT,
    NOON,
    _back_to_before,
    _in_a_row,
    _Person,
    _reading,
    _same,
    _settle_older_uploads,
    _stage,
    _z,
    person,  # noqa: F401
    pytestmark,  # noqa: F401
)

ROOT = Path(__file__).resolve().parents[2]
WEEKS = timedelta(days=14)


def _from_healthkit(samples: list[dict], *, ids: bool) -> list[dict]:
    kept = [
        {"startDate": s.get("date"), "endDate": s.get("date"), **s, "provider_object_id": None}
        for s in samples
    ]
    return [{**s, **({"uuid": str(uuid4()).upper()} if ids else {})} for s in kept]


@pytest.mark.parametrize("ids", [True, False])
@pytest.mark.parametrize("iphone_first", [True, False])
async def test_the_same_ring_on_both_phones_stays_as_it_was(
    person: _Person,  # noqa: F811
    ids: bool,
    iphone_first: bool,
) -> None:
    person.older_server = True
    parts = [(3, "Core"), (2, "Deep"), (3, "Core")]

    async def iphone() -> None:
        night = _from_healthkit(_in_a_row("", NIGHT, parts), ids=ids)
        await person.iphone("sleep_analysis", night)
        await person.iphone("body_mass", _from_healthkit([_reading(NOON, 70, "")], ids=ids))

    if iphone_first:
        await iphone()
    await person.android("sleep_analysis", _in_a_row("n1", NIGHT, parts))
    for value in (70, 71):
        await person.android("body_mass", [_reading(NOON, value, "m1")])
    if not iphone_first:
        await iphone()
    before = await person.everything()
    assert await person.nights() == [(NIGHT, 8.0, 2.0, 6.0)]
    assert (await _settle_older_uploads()).skipped == 0
    _same(await person.everything(), before)
    assert 70.0 in [row[1] for row in await person.active("body.weight")]


@pytest.mark.parametrize("v2", [True, False])
async def test_an_iphone_that_comes_later_keeps_what_was_repaired(
    person: _Person,  # noqa: F811
    v2: bool,
) -> None:
    person.older_server = True
    for start in (NIGHT, NIGHT + WEEKS):
        await person.android("sleep_analysis", [_stage(_z(start), None, start, 8, "Asleep")])
        earlier = start - timedelta(minutes=15)
        await person.android("sleep_analysis", [_stage(_z(start), None, earlier, 8.25, "Asleep")])
    for at in (NOON, NOON + WEEKS):
        for steps in (5000, 5200):
            await person.android("step_count", [_reading(at, steps, _z(at))])
    assert len(await person.nights()) == 4
    await _settle_older_uploads()
    first, second = (start - timedelta(minutes=15) for start in (NIGHT, NIGHT + WEEKS))
    repaired = [(first, 8.25, 0.0, 8.25), (second, 8.25, 0.0, 8.25)]
    assert await person.nights() == repaired
    person.older_server = False

    # The same ring on an iPhone: the first of the two nights, and that day's steps.
    night = _from_healthkit([_stage("", None, first, 8.25, "Asleep")], ids=True)
    await person.iphone("sleep_analysis", night, v2=v2)
    walk = _from_healthkit([_reading(NOON + timedelta(hours=1), 40, "")], ids=True)
    walk = [{**sample, "unit": "count"} for sample in walk]
    await person.iphone("step_count", walk, v2=v2)
    assert await person.nights() == repaired
    days = [(NOON.date(), 5200), ((NOON + WEEKS).date(), 5200)]
    assert await person.day_rows() == days

    # From now on a correction beside the iPhone's data is one more value, as before 1.9.7.
    # Two weeks later the Android phone has the name for itself.
    for at in (NOON, NOON + WEEKS):
        await person.android("step_count", [_reading(at, 6000, _z(at))])
    assert await person.active("activity.steps") == [
        (NOON, 5200.0, None),
        (NOON, 6000.0, None),
        (NOON + timedelta(hours=1), 40.0, None),
        (NOON + WEEKS, 6000.0, None),
    ]
    assert await person.day_rows() == [days[0], ((NOON + WEEKS).date(), 6000)]
    kept = await person.everything()
    assert (await _settle_older_uploads()).skipped == 0
    _same(await person.everything(), kept)


@pytest.mark.parametrize("live", [True, False])
async def test_who_changed_from_an_iphone_to_android_has_both_parts(
    person: _Person,  # noqa: F811
    live: bool,
) -> None:
    old_night = _from_healthkit(_in_a_row("", NIGHT - WEEKS, [(4, "Core"), (4, "Deep")]), ids=True)
    await person.iphone("sleep_analysis", old_night)
    await person.iphone("step_count", _from_healthkit([_reading(NOON - WEEKS, 40, "")], ids=True))
    from_iphone = await person.everything()
    person.older_server = not live
    for steps in (5000, 5200):
        await person.android("step_count", [_reading(NOON, steps, "s1")])
    for start, hours in ((NIGHT, 8), (NIGHT - timedelta(minutes=15), 8.25)):
        await person.android("sleep_analysis", [_stage("n1", None, start, hours, "Asleep")])
    if not live:
        assert (await _settle_older_uploads()).skipped == 0
    assert await person.day_rows() == [(NOON.date(), 5200)]
    now = await person.everything()
    assert len(now["nights"]) == 2 and len(now["values"]) == 5
    for table, rows in from_iphone.items():
        assert set(rows) <= set(now[table]), table


async def test_an_upload_during_the_repair_can_be_put_back(person: _Person) -> None:  # noqa: F811
    person.older_server = True
    await person.android("step_count", [_reading(NOON, 5000, "s1")])
    await _settle_older_uploads()
    await _back_to_before(person)
    person.older_server = False
    await person.android("step_count", [_reading(NOON, 5200, "s1")])
    before = await person.everything()
    assert [row[1] for row in await person.active("activity.steps")] == [5000.0, 5200.0]
    await _settle_older_uploads()
    assert await person.active("activity.steps") == [(NOON, 5200.0, None)]
    await _back_to_before(person)
    back = await person.everything()
    await _settle_older_uploads()
    _same(back, before)
    assert await person.day_rows() == [(NOON.date(), 5200)]
