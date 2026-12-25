"""Two Android phones of one person that send the same readings.

A value is stored once, whoever sent it last. Each phone's day and night still counts all
that the phone sent, and nothing counts twice on one phone. Every right number below is
added up by hand from what the phones send.

Skipped unless ``E2E_BASE_URL`` + ``E2E_DATABASE_URL`` are set (``make e2e``).
"""

from __future__ import annotations

import asyncio
import copy
from datetime import timedelta
from uuid import uuid4

import pytest

from tests.e2e.test_android_deletions_e2e import NOT_YET, _answer
from tests.e2e.test_android_deletions_e2e import _delete as _delete_once
from tests.e2e.test_android_numbers_e2e import (  # noqa: F401 - the fixture is used by name
    FIT,
    NIGHT,
    NOON,
    SAMSUNG,
    _in_a_row,
    _Person,
    _reading,
    _same,
    _settle_older_uploads,
    _stage,
    person,
    pytestmark,
)

EARLY = NOON - timedelta(hours=2)
LATE = NOON + timedelta(hours=2)
FOUR_HOURS = [(1, "Core"), (1, "Deep"), (1, "REM"), (1, "Core")]


async def _delete(*args, **kwargs) -> dict:
    """As the app: ask again after "not yet". A new person in a full database gets that
    answer until the server has looked at the uploads that were there before."""
    for _ in range(60):
        answer = await _delete_once(*args, **kwargs)
        if answer != NOT_YET:
            break
        await asyncio.sleep(1)
    return answer


def _second_phone(person: _Person) -> _Person:  # noqa: F811
    """Another phone of the same person."""
    second = copy.copy(person)
    second.phone = f"Galaxy {person.owner.hex[:8]}"
    second.install = str(uuid4())
    return second


async def _days(person: _Person) -> dict[str, float]:  # noqa: F811
    return dict(
        await person.rows(
            "SELECT devices.device_type, sum(day.steps)::float8 FROM daily_activity AS day "
            "JOIN devices ON devices.id = day.device_id WHERE day.owner_id = $1 GROUP BY 1",
            person.owner,
        )
    )


async def _hours(person: _Person) -> dict[str, float]:  # noqa: F811
    return dict(
        await person.rows(
            "SELECT devices.device_type, sum(night.total_duration_ms) / 3600000.0::float8 "
            "FROM sleep_sessions AS night JOIN devices ON devices.id = night.device_id "
            "WHERE night.owner_id = $1 AND night.status = 'active' GROUP BY 1",
            person.owner,
        )
    )


async def _all_say(person: _Person, wanted: dict[str, float], stored: float) -> None:  # noqa: F811
    assert await _days(person) == wanted
    assert sorted(v for _, v in await person.daily("activity.steps")) == sorted(wanted.values())
    assert sum(row[1] for row in await person.active("activity.steps")) == stored


@pytest.mark.parametrize("older", [False, True])
@pytest.mark.parametrize("fuller_first", [True, False])
async def test_the_same_steps_count_for_both_phones(
    person: _Person,  # noqa: F811
    fuller_first: bool,
    older: bool,
) -> None:
    second = _second_phone(person)
    person.older_server = second.older_server = older
    full = [_reading(EARLY, 100, "a1"), _reading(NOON, 250, "a2"), _reading(LATE, 300, "a3")]
    uploads = [(person, full), (second, [_reading(NOON, 250, "b1")])]
    for phone, samples in uploads if fuller_first else reversed(uploads):
        await phone.android("step_count", samples)
    if older:
        await _settle_older_uploads()
    await _all_say(person, {person.phone: 650, second.phone: 250}, stored=650)

    person.older_server = second.older_server = False
    await person.android("step_count", [_reading(LATE + timedelta(hours=1), 10, "a4")])
    await _all_say(person, {person.phone: 660, second.phone: 250}, stored=660)


@pytest.mark.parametrize("older", [False, True])
@pytest.mark.parametrize("fuller_first", [True, False])
async def test_a_night_on_two_phones_is_whole_on_both(
    person: _Person,  # noqa: F811
    fuller_first: bool,
    older: bool,
) -> None:
    second = _second_phone(person)
    person.older_server = second.older_server = older
    uploads = [
        (person, _in_a_row("a", NIGHT, FOUR_HOURS)),
        (second, _in_a_row("b", NIGHT, FOUR_HOURS[:2])),
    ]
    for phone, samples in uploads if fuller_first else reversed(uploads):
        await phone.android("sleep_analysis", samples)
    if older:
        await _settle_older_uploads()
    assert await _hours(person) == {person.phone: 4, second.phone: 2}
    assert len(await person.active("sleep.stage")) == 4


@pytest.mark.parametrize("older", [False, True])
@pytest.mark.parametrize("owner_moves", [False, True])
async def test_a_correction_leaves_the_same_reading_of_the_other_phone(
    person: _Person,  # noqa: F811
    owner_moves: bool,
    older: bool,
) -> None:
    second = _second_phone(person)
    person.older_server = second.older_server = older
    await person.android("step_count", [_reading(NOON, 250, "a1")])
    await second.android("step_count", [_reading(NOON, 250, "b1")])
    # The value is stored under the second phone: once its own record moves, once the other.
    moving, staying = (second, person) if owner_moves else (person, second)
    await moving.android("step_count", [_reading(LATE, 250, "b1" if owner_moves else "a1")])
    if older:
        await _settle_older_uploads()
    assert await person.active("activity.steps") == [(NOON, 250.0, None), (LATE, 250.0, None)]
    await _all_say(person, {moving.phone: 250, staying.phone: 250}, stored=500)


async def test_a_correction_leaves_the_same_reading_of_the_same_app(
    person: _Person,  # noqa: F811
) -> None:
    await person.android("step_count", [_reading(NOON, 250, "a1"), _reading(NOON, 250, "a2")])
    await _all_say(person, {person.phone: 250}, stored=250)
    await person.android("step_count", [_reading(LATE, 250, "a2")])
    await _all_say(person, {person.phone: 500}, stored=500)


@pytest.mark.parametrize("second_app", [FIT, SAMSUNG])
async def test_the_same_reading_twice_on_one_phone_counts_once(
    person: _Person,  # noqa: F811
    second_app: str,
) -> None:
    for _ in range(2):
        await person.android("step_count", [_reading(NOON, 5000, "a")])
        await person.android("step_count", [_reading(NOON, 5000, "b")], app=second_app)
        await person.android("sleep_analysis", _in_a_row("a", NIGHT, FOUR_HOURS))
        await person.android("sleep_analysis", _in_a_row("b", NIGHT, FOUR_HOURS), app=second_app)
    assert await _days(person) == {person.phone: 5000}
    assert await person.daily("activity.steps") == [(1, 5000.0)]
    assert await _hours(person) == {person.phone: 4}


@pytest.mark.parametrize("deleted_on_last", [False, True])
async def test_a_deleted_reading_still_counts_for_the_phone_that_has_it_too(
    person: _Person,  # noqa: F811
    deleted_on_last: bool,
) -> None:
    """The value is stored under the second phone, the last one that sent it."""
    second = _second_phone(person)
    await person.android("step_count", [_reading(EARLY, 100, "a1"), _reading(NOON, 250, "a2")])
    await second.android("step_count", [_reading(NOON, 250, "b1"), _reading(LATE, 40, "b2")])
    await _all_say(person, {person.phone: 350, second.phone: 290}, stored=390)

    first_answer = await _delete(
        person,
        "step_count",
        "b1" if deleted_on_last else "a2",
        install=second.install if deleted_on_last else None,
    )
    assert first_answer == _answer(1)
    left = {person.phone: 350, second.phone: 40} if deleted_on_last else None
    await _all_say(person, left or {person.phone: 100, second.phone: 290}, stored=390)

    # When the other phone deletes its record as well, nobody holds the reading any more.
    await _delete(
        person,
        "step_count",
        "a2" if deleted_on_last else "b1",
        install=None if deleted_on_last else second.install,
    )
    await _all_say(person, {person.phone: 100, second.phone: 40}, stored=140)
    assert (
        await person.rows(
            "SELECT record_id FROM phone_same_readings WHERE owner_id = $1", person.owner
        )
        == []
    )


async def test_a_deleted_night_stays_on_the_phone_that_has_it_too(
    person: _Person,  # noqa: F811
) -> None:
    second = _second_phone(person)
    await person.android("sleep_analysis", _in_a_row("a", NIGHT, FOUR_HOURS))
    await second.android("sleep_analysis", _in_a_row("b", NIGHT, FOUR_HOURS))
    assert await _delete(person, "sleep_analysis", "b", install=second.install) == _answer(1)
    assert await _hours(person) == {person.phone: 4}
    assert await _delete(person, "sleep_analysis", "a") == _answer(1)
    assert await _hours(person) == {}
    assert await person.active("sleep.stage") == []


async def test_what_1_9_7_has_counted_wrong_is_right_again(person: _Person) -> None:  # noqa: F811
    """1.9.7 named the records and knew nothing of the readings two phones share."""
    second = _second_phone(person)
    await person.android("step_count", [_reading(EARLY, 400, "a1"), _reading(NOON, 250, "a2")])
    await second.android("step_count", [_reading(NOON, 250, "b1")])
    await person.android("sleep_analysis", _in_a_row("a", NIGHT, FOUR_HOURS))
    await second.android("sleep_analysis", [_stage("b", 0, NIGHT, 1, "Core")])
    right = await person.everything()
    await person.rows("DELETE FROM phone_same_readings WHERE owner_id = $1", person.owner)
    await person.rows(
        "UPDATE phone_uploads_settled SET same_noted = FALSE WHERE raw_id IN (SELECT id FROM "
        "raw_ingestion_log WHERE raw_payload->>'bridge_install_id' = ANY($1::text[]))",
        [str(person.owner), second.install],
    )
    await person.rows(
        "UPDATE daily_activity SET steps = 400 WHERE owner_id = $1 AND steps = 650", person.owner
    )
    assert await _days(person) == {person.phone: 400, second.phone: 250}

    assert (await _settle_older_uploads()).skipped == 0
    _same(await person.everything(), right)
    await _all_say(person, {person.phone: 650, second.phone: 250}, stored=650)
    assert (await _settle_older_uploads()).uploads == 0


async def test_an_upload_that_cannot_be_read_does_not_start_it_all_again(
    person: _Person,  # noqa: F811
) -> None:
    await person.android("step_count", [{**_reading(NOON, 1, "a1"), "qty": "many"}])
    await person.android("a_kind_nobody_knows", [_reading(NOON, 1, "a2")])
    marks = await person.rows(
        "SELECT done.same_noted FROM raw_ingestion_log AS raw "
        "LEFT JOIN phone_uploads_settled AS done ON done.raw_id = raw.id "
        "WHERE raw.raw_payload->>'bridge_install_id' = $1",
        str(person.owner),
    )
    assert marks == [(True,), (True,)]
