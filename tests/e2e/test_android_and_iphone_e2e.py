"""One person with an iPhone and an Android phone, and what the pages then show.

A ring's app has the same name on both phones, and the older tables tell sources apart by
that name only. There the server leaves every row as versions before 1.9.7 wrote it.
"""

from __future__ import annotations

import asyncio
import json
import re
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from storage.timescale import older_phone_uploads, phone_records

from tests.e2e.test_android_numbers_e2e import (
    FIT,
    NIGHT,
    NOON,
    SAMSUNG,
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


async def test_a_watch_with_the_same_value_does_not_take_the_phones_away(
    person: _Person,  # noqa: F811
) -> None:
    """A value without an id is known by its time and size: the watch's takes its place."""
    person.older_server = True
    for value in (70, 71):
        await person.android("body_mass", [_reading(NOON, value, "m1")])
    watch = _from_healthkit([_reading(NOON, 71, "")], ids=False)
    await person.iphone("body_mass", watch, source=f"Watch {person.phone}")

    async def readings() -> list[tuple]:
        return await person.rows(
            "SELECT device.device_type, reading.value FROM quantity_samples AS reading "
            "JOIN devices AS device ON device.id = reading.device_id "
            "WHERE reading.owner_id = $1 ORDER BY 1",
            person.owner,
        )

    both = [(person.phone, 71.0), (f"Watch {person.phone}", 71.0)]
    assert await readings() == both
    assert (await _settle_older_uploads()).skipped == 0
    assert await readings() == both
    assert await person.active("body.weight") == [(NOON, 71.0, None)]

    # The phone moves its reading: the watch keeps its own.
    person.older_server = False
    later = NOON + timedelta(minutes=5)
    await person.android("body_mass", [_reading(later, 72, "m1")])
    await person.android("body_mass", [_reading(later, 73, "m1")])
    assert (f"Watch {person.phone}", 71.0) in await readings()
    assert await person.active("body.weight") == [(NOON, 71.0, None), (later, 73.0, None)]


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


async def test_a_day_with_two_phones_is_not_added_up_on_a_board(
    person: _Person,  # noqa: F811
) -> None:
    today = date.fromisoformat(str((await person.rows("SELECT current_date"))[0][0]))
    for back in range(1, 7):
        day = datetime.combine(today - timedelta(days=back), time(), UTC)
        for metric, iphone, android in (
            ("step_count", 8000, 5000),
            ("active_energy_burned", 400, 300),
        ):
            total = {"date": _z(day), "qty": iphone, "aggregation": "day_total"}
            total |= {"localDate": day.date().isoformat(), "uuid": str(uuid4())}
            await person.iphone(metric, [total], source="HealthKit Statistics")
            reading = _reading(day + timedelta(hours=9), android, f"{metric}{back}")
            await person.android(metric, [reading])
    assert len(await person.day_rows()) == 12

    boards = json.loads((ROOT / "deploy/grafana/dashboards/activity.json").read_text())
    shown = {}
    for panel in boards["panels"]:
        for target in panel.get("targets", []):
            sql = target["rawSql"].replace("$person", str(person.owner))
            sql = sql.replace("IN ($device)", "IN (SELECT id FROM devices)")
            sql = re.sub(r"\$__timeFilter\([\w.]+\)", "TRUE", sql)
            shown[panel["title"]] = [row[-1] for row in await person.rows(sql)]
    assert shown["Daily Steps"] == [8000] * 6
    assert shown["Active Calories Trend"] == [400.0] * 6
    assert shown["Avg Daily Steps (30d)"] == [8000]
    assert shown["Total Calories This Week"] == [2400]
    assert shown["Steps Heatmap by Day of Week"] == [8000] * 6
    assert len(shown["Daily Steps by Device"]) == 12


async def _whose(
    person: _Person,  # noqa: F811
    metric: str,
) -> list[tuple]:
    """Every value that counts: when, how much, and whether it is the Android phone's."""
    return await person.rows(
        "SELECT interval_start, COALESCE(numeric_value::text, code), "
        "provenance ? 'phone_record_id' FROM canonical_observations "
        "WHERE owner_id = $1 AND metric_id = $2 AND status = 'active' ORDER BY 1, 2, 3",
        person.owner,
        metric,
    )


@pytest.mark.parametrize("live", [True, False])
@pytest.mark.parametrize("v2", [True, False])
@pytest.mark.parametrize(
    ("metric", "canonical"), [("body_mass", "body.weight"), ("step_count", "activity.steps")]
)
async def test_a_correction_leaves_the_same_reading_of_another_app(
    person: _Person,  # noqa: F811
    live: bool,
    v2: bool,
    metric: str,
    canonical: str,
) -> None:
    person.older_server = not live
    for at in (NOON, NOON + WEEKS):
        await person.iphone(metric, [{"date": _z(at), "qty": 70}], source="Withings", v2=v2)
    streams = "SELECT DISTINCT stream_id FROM canonical_observations WHERE owner_id = $1"
    from_iphone = await person.rows(streams, person.owner)
    # Sent twice before the correction: the second time the value was the phone's already.
    await person.android(metric, [_reading(NOON, 70, "r1")])
    await person.android(metric, [_reading(NOON, 70, "r1"), _reading(NIGHT, 60, "r2")])
    await person.android(metric, [_reading(NOON, 71, "r1")])
    before = await person.everything()
    if not live:
        assert (await _settle_older_uploads()).skipped == 0
    kept = [
        (NIGHT, "60", True),
        (NOON, "70", False),
        (NOON, "71", True),
        (NOON + WEEKS, "70", False),
    ]
    assert await _whose(person, canonical) == kept
    assert (
        await person.rows(
            f"{streams} AND NOT provenance ? 'phone_record_id' AND status = 'active'", person.owner
        )
        == from_iphone
    )
    if metric == "step_count":
        assert (NOON.date(), 71) in await person.day_rows()
    settled = await person.everything()
    if not live:
        await _back_to_before(person)
        _same(await person.everything(), before)
        assert [row[2] for row in await _whose(person, canonical)] == [True, True, True, False]
        assert (await _settle_older_uploads()).skipped == 0
        _same(await person.everything(), settled)
        person.older_server = False
    # The phone takes its correction back, and corrects once more.
    await person.android(metric, [_reading(NOON, 70, "r1"), _reading(NOON, 1, "r3")])
    assert (NOON, "70", True) in await _whose(person, canonical)
    await person.android(metric, [_reading(NOON, 72, "r1")])
    assert await _whose(person, canonical) == sorted(
        [*kept[:2], (NOON, "72", True), (NOON, "1", True), kept[3]]
    )


@pytest.mark.parametrize("live", [True, False])
async def test_a_corrected_night_leaves_the_same_night_of_another_app(
    person: _Person,  # noqa: F811
    live: bool,
) -> None:
    person.older_server = not live
    parts = [(3, "Core"), (2, "Deep"), (3, "Core")]
    theirs = _from_healthkit(_in_a_row("", NIGHT, parts), ids=False)
    await person.iphone("sleep_analysis", [{**s, "source": "Oura"} for s in theirs])
    await person.android("sleep_analysis", _in_a_row("n1", NIGHT, parts))
    moved = NIGHT + timedelta(minutes=3)
    await person.android("sleep_analysis", _in_a_row("n1", moved, parts))
    if not live:
        assert (await _settle_older_uploads()).skipped == 0
    assert [row[2] for row in await _whose(person, "sleep.stage")] == [False, True] * 3
    assert sorted(await person.nights()) == [(NIGHT, 8.0, 2.0, 6.0), (moved, 8.0, 2.0, 6.0)]


def _ring_night(ids: bool = True) -> list[dict]:
    parts = [(2, "Core"), (1, "Deep"), (1, "REM"), (2, "Core")]
    return _from_healthkit(_in_a_row("", NIGHT - timedelta(minutes=7), parts), ids=ids)


async def _a_night_and_its_correction(person: _Person, live: bool = False) -> tuple:  # noqa: F811
    """What an older server stored, and the two nights that Grafana shows.

    ``live``: this version took the correction, before the repair had come to it.
    """
    person.older_server = True
    for start, light in ((NIGHT, 4), (NIGHT + timedelta(minutes=2), 2)):
        if live and start != NIGHT:
            await _back_to_before(person)
            person.older_server = False
        parts = [(light, "Core"), (1, "Deep"), (1, "REM")]
        await person.android("sleep_analysis", _in_a_row("n1", start, parts))
    nights = await person.nights()
    assert [night[1] for night in nights] == [6.0, 4.0]
    return await person.everything(), nights


async def _has_every_row(person: _Person, before: dict[str, list[tuple]]) -> None:  # noqa: F811
    now = await person.everything()
    for table, rows in before.items():
        assert set(rows) <= set(now[table]), table
    # The server that the other tests use has to be up to date again.
    assert (await _settle_older_uploads()).skipped == 0


@pytest.mark.parametrize("v2", [True, False])
@pytest.mark.parametrize("at", ["_build_nights", "_replace_older_values"])
async def test_an_iphone_night_that_comes_while_a_night_is_settled_stays_whole(
    person: _Person,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    at: str,
    v2: bool,
) -> None:
    """The first night under the ring's name from an iPhone, in the middle of the repair."""
    before, _ = await _a_night_and_its_correction(person)
    uploads: list[asyncio.Task] = []
    step = getattr(phone_records, at)

    async def meanwhile(*args, **kwargs):
        if not uploads:
            night = person.iphone("sleep_analysis", _ring_night(), v2=v2)
            uploads.append(asyncio.create_task(night))
            await asyncio.wait(uploads, timeout=2)
        return await step(*args, **kwargs)

    monkeypatch.setattr(phone_records, at, meanwhile)
    assert (await _settle_older_uploads()).skipped == 0
    await uploads[0]
    begin = NIGHT - timedelta(minutes=7)
    theirs = [begin, *(begin + timedelta(hours=hours) for hours in (2, 3, 4))]
    assert (begin, 6.0, 1.0, 4.0) in await person.nights()
    assert [time for time, _ in await person.stages() if time in theirs] == theirs
    await _back_to_before(person)
    assert [time for time, _ in await person.stages() if time in theirs] == theirs
    await _has_every_row(person, before)


@pytest.mark.parametrize("live", [True, False])
async def test_an_iphone_night_between_a_night_and_its_correction_leaves_the_newest(
    person: _Person,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    live: bool,
) -> None:
    before, nights = await _a_night_and_its_correction(person, live)
    settle, seen = older_phone_uploads._settle_one, []

    async def one_after_the_other(session_factory, place, raw_id, settled):
        mine = await person.rows(
            "SELECT 1 FROM raw_ingestion_log WHERE id = $1 "
            "AND raw_payload->>'bridge_install_id' = $2",
            raw_id,
            str(person.owner),
        )
        seen.extend(mine)
        if mine and len(seen) == 2:
            await person.iphone("sleep_analysis", _ring_night())
        await settle(session_factory, place, raw_id, settled)

    monkeypatch.setattr(older_phone_uploads, "_settle_one", one_after_the_other)
    assert (await _settle_older_uploads()).skipped == 0
    assert len(seen) == 2
    ours = (NIGHT - timedelta(minutes=7), 6.0, 1.0, 4.0)
    assert await person.nights() == [ours, nights[1]]
    await _back_to_before(person)
    assert await person.nights() == [ours, *nights]
    await _has_every_row(person, before)


async def test_a_night_that_got_a_stage_since_does_not_stop_the_way_back(
    person: _Person,  # noqa: F811
) -> None:
    before, _ = await _a_night_and_its_correction(person)
    await _settle_older_uploads()
    # The row of the night stays as it is, and one more stage names it.
    await person.rows(
        "INSERT INTO sleep_stages (time, device_id, owner_id, stage, duration_ms, session_id) "
        "SELECT start_time + interval '5 minutes', device_id, owner_id, 'awake', 0, id "
        "FROM sleep_sessions WHERE owner_id = $1 AND status = 'active'",
        person.owner,
    )
    await _back_to_before(person)
    await _has_every_row(person, before)


@pytest.mark.parametrize("older_server", [True, False])
@pytest.mark.parametrize("app", [FIT, SAMSUNG])
async def test_a_night_stored_again_since_does_not_stop_the_way_back(
    person: _Person,  # noqa: F811
    app: str,
    older_server: bool,
) -> None:
    """A night begins once more where the repair had put one aside."""
    person.older_server = True
    record = "n1" if app == FIT else "n2"
    await person.android("body_mass", [_reading(NOON, 70, "m1")])
    await person.android("body_mass", [_reading(NOON, 71, "m1")])
    first = [(4, "Core"), (1, "Deep")]
    other = NIGHT + timedelta(minutes=15)
    await person.android("sleep_analysis", _in_a_row(record, other, first), app=app)
    await person.android("sleep_analysis", _in_a_row("n1", NIGHT, [*first, (1, "REM")]))
    nights = await person.nights()
    before = await person.everything()
    assert [night[0] for night in nights] == [NIGHT, other]
    await _settle_older_uploads()
    assert [night[0] for night in await person.nights()] == [NIGHT]

    person.older_server = older_server
    grown = [(5, "Core"), (2, "Deep"), (1, "REM")]
    await person.android("sleep_analysis", _in_a_row(record, other, grown), app=app)
    again = (other, 8.0, 2.0, 5.0)
    assert again in await person.nights()
    _, changed_since, _ = await _back_to_before(person)
    assert changed_since >= 1
    # This version put the first night aside for the new one: a later change stays.
    assert await person.nights() == ([nights[0], again] if older_server else [again])
    now = await person.everything()
    assert now["values"][:1] == before["values"][:1]
    # What this version corrected itself is not undone.
    assert (set(before["values"]) <= set(now["values"])) == older_server
    assert set(before["quantity_samples"]) == set(now["quantity_samples"])
    assert await _back_to_before(person) == (0, 0, 0)
    _same(await person.everything(), now)
    assert (await _settle_older_uploads()).skipped == 0
    assert again in await person.nights()
