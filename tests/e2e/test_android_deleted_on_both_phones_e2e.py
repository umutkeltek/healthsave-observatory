"""One record that two Android phones have sent, and that a person deletes on both.

It counts until the last phone that sent it has said that it is gone. As long as one phone
can still have it, it stays.

Skipped unless ``E2E_BASE_URL`` + ``E2E_DATABASE_URL`` are set (``make e2e``).
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta

import pytest

from tests.e2e.test_android_deletions_e2e import SEEN, _answer
from tests.e2e.test_android_numbers_e2e import (  # noqa: F401 - the fixture is used by name
    NIGHT,
    NOON,
    _in_a_row,
    _Person,
    _reading,
    _same,
    _settle_older_uploads,
    _z,
    person,
    pytestmark,
)
from tests.e2e.test_android_two_phones_e2e import FOUR_HOURS, _days, _delete, _hours, _second_phone

RUN = {
    "name": "Running",
    "start": _z(NOON),
    "end": _z(NOON + timedelta(minutes=45)),
    "duration": 2700,
    "provider_object_id": "r1",
}
KINDS = {
    "step_count": [_reading(NOON, 250, "r1")],
    "body_mass": [_reading(NOON, 70, "r1")],
    "oxygen_saturation": [_reading(NOON, 96, "r1")],
    "heart_rate": [_reading(NOON + timedelta(minutes=i), 60 + i, f"r1#{i}") for i in range(3)],
    "sleep_analysis": _in_a_row("r1", NIGHT, FOUR_HOURS),
    "workouts": [RUN],
}


async def _gone_on(phone: _Person, metric: str, only_from: datetime = SEEN) -> dict:
    return await _delete(phone, metric, "r1", install=phone.install, only_from=only_from)


async def _lines(person: _Person) -> list[tuple]:  # noqa: F811
    return await person.rows(
        "SELECT removed FROM phone_deleted_records WHERE owner_id = $1 ORDER BY raw_id",
        person.owner,
    )


async def _look_at_all_uploads_again(person: _Person, *phones: _Person) -> None:  # noqa: F811
    """As after an update."""
    await person.rows("DELETE FROM phone_same_readings WHERE owner_id = $1", person.owner)
    await person.rows(
        "UPDATE phone_uploads_settled SET same_noted = FALSE WHERE raw_id IN (SELECT id FROM "
        "raw_ingestion_log WHERE raw_payload->>'bridge_install_id' = ANY($1::text[]))",
        [phone.install or str(person.owner) for phone in phones],
    )
    settled = await _settle_older_uploads()
    assert settled.uploads > 0 and settled.skipped == 0


@pytest.mark.parametrize("last_sender_first", [False, True])
@pytest.mark.parametrize("metric", KINDS)
async def test_a_record_goes_with_the_last_phone_that_deletes_it(
    person: _Person,  # noqa: F811
    metric: str,
    last_sender_first: bool,
) -> None:
    second = _second_phone(person)
    empty = await person.everything()
    for phone in (person, second):
        await phone.android(metric, KINDS[metric])
    both = await person.everything()
    assert both != empty

    first, last = (second, person) if last_sender_first else (person, second)
    assert await _gone_on(first, metric) == _answer(0, 1)
    assert await person.everything() == both
    assert await _gone_on(last, metric) == _answer(1)
    assert await person.everything() == empty

    # A lost answer: each phone hears the same again, and nothing changes.
    assert await _gone_on(first, metric) == _answer(0, 1)
    assert await _gone_on(last, metric) == _answer(1)
    assert await _lines(person) == [(False,), (True,)]
    await _look_at_all_uploads_again(person, person, second)
    assert await person.everything() == empty
    assert (
        await person.rows("SELECT 1 FROM phone_same_readings WHERE owner_id = $1", person.owner)
        == []
    )


async def test_both_messages_at_one_moment(person: _Person) -> None:  # noqa: F811
    second = _second_phone(person)
    for phone in (person, second):
        await phone.android("body_mass", KINDS["body_mass"])
    answers = await asyncio.gather(_gone_on(person, "body_mass"), _gone_on(second, "body_mass"))
    assert sorted(answer["removed"] for answer in answers) == [0, 1]
    assert await person.active("body.weight") == []


async def test_what_each_phone_still_has_stays_on_its_day(person: _Person) -> None:  # noqa: F811
    second = _second_phone(person)
    later = NOON + timedelta(hours=1)
    await person.android("step_count", [_reading(NOON, 250, "r1"), _reading(later, 100, "a")])
    await second.android("step_count", [_reading(NOON, 250, "r1"), _reading(later, 40, "b")])
    await person.android("sleep_analysis", _in_a_row("r1", NIGHT, FOUR_HOURS))
    await second.android("sleep_analysis", _in_a_row("r1", NIGHT, FOUR_HOURS))
    for metric in ("step_count", "sleep_analysis"):
        assert await _gone_on(person, metric) == _answer(0, 1)
        assert await _gone_on(second, metric) == _answer(1)
    assert await _days(person) == {person.phone: 100, second.phone: 40}
    assert await _hours(person) == {}


async def test_a_record_that_was_put_back_stays(person: _Person) -> None:  # noqa: F811
    second = _second_phone(person)
    for phone in (person, second):
        await phone.android("body_mass", KINDS["body_mass"])
    assert await _gone_on(person, "body_mass") == _answer(0, 1)
    await person.android("body_mass", KINDS["body_mass"])
    assert await _gone_on(second, "body_mass") == _answer(0, 1)
    assert len(await person.active("body.weight")) == 1
    again = SEEN + timedelta(days=1)
    assert await _gone_on(person, "body_mass", again) == _answer(1)
    assert await person.active("body.weight") == []


async def _sent(person: _Person) -> list[tuple]:  # noqa: F811
    """Every upload with samples from this phone, and whose it is by its receipt."""
    return await person.rows(
        "SELECT raw.id, receipt.owner_id FROM raw_ingestion_log AS raw "
        "LEFT JOIN healthsave_sync_receipts AS receipt ON receipt.raw_log_id = raw.id "
        "WHERE raw.raw_payload->>'bridge_install_id' = $1 "
        "AND raw.raw_payload->'samples' <> '[]' ORDER BY raw.id",
        person.install or str(person.owner),
    )


@pytest.mark.parametrize("metric", KINDS)
async def test_put_back_unchanged_on_one_phone(person: _Person, metric: str) -> None:  # noqa: F811
    """The app then sends the same upload with the same key as before."""
    person.with_key = True
    await person.android(metric, KINDS[metric])
    before = await person.everything()
    for day in range(2):
        assert await _gone_on(person, metric, SEEN + timedelta(days=day)) == _answer(1)
        assert (await person.everything())["values"] == []
        await person.android(metric, KINDS[metric])
        assert await person.everything() == before
        # A retry is still a retry.
        await person.android(metric, KINDS[metric])
        assert len(await _sent(person)) == 2 + day
    await _look_at_all_uploads_again(person, person)
    assert await person.everything() == before


@pytest.mark.parametrize("metric", KINDS)
async def test_put_back_unchanged_on_one_of_two_phones(
    person: _Person,  # noqa: F811
    metric: str,
) -> None:
    person.with_key = True
    second = _second_phone(person)
    for phone in (person, second):
        await phone.android(metric, KINDS[metric])
    before = await person.everything()
    assert await _gone_on(second, metric) == _answer(0, 1)
    await second.android(metric, KINDS[metric])
    assert await _gone_on(person, metric) == _answer(0, 1)
    assert await person.everything() == before
    assert await _gone_on(second, metric, SEEN + timedelta(days=1)) == _answer(1)
    assert (await person.everything())["values"] == []


async def test_the_first_upload_still_belongs_to_the_person(person: _Person) -> None:  # noqa: F811
    """Only its receipt says so. Without one it would count for the first person."""
    person.with_key = True
    await person.android("body_mass", KINDS["body_mass"])
    assert await _gone_on(person, "body_mass") == _answer(1)
    await asyncio.gather(*(person.android("body_mass", KINDS["body_mass"]) for _ in range(4)))
    assert [owner for _, owner in await _sent(person)] == [person.owner] * 2


async def test_a_retry_without_the_deleted_record_stays_a_retry(
    person: _Person,  # noqa: F811
) -> None:
    person.with_key = True
    other = [_reading(NOON + timedelta(hours=1), 71, "other")]
    await person.android("body_mass", KINDS["body_mass"])
    await person.android("body_mass", other)
    assert await _gone_on(person, "body_mass") == _answer(1)
    await person.android("body_mass", other)
    assert len(await _sent(person)) == 2
    assert [row[1] for row in await person.active("body.weight")] == [71.0]


async def test_only_the_sending_since_its_own_deletion_counts(
    person: _Person,  # noqa: F811
) -> None:
    """The phone that has not deleted it yet may send it as often as it likes."""
    second = _second_phone(person)
    for phone in (person, second):
        await phone.android("body_mass", KINDS["body_mass"])
    assert await _gone_on(person, "body_mass") == _answer(0, 1)
    await second.android("body_mass", KINDS["body_mass"])
    assert await _gone_on(second, "body_mass") == _answer(1)
    await second.android("body_mass", KINDS["body_mass"])
    assert len(await person.active("body.weight")) == 1


@pytest.mark.parametrize("cleaned_first", [True, False])
async def test_what_one_phone_only_cleaned_up_stays(
    person: _Person,  # noqa: F811
    cleaned_first: bool,
) -> None:
    second = _second_phone(person)
    for phone in (person, second):
        await phone.android("body_mass", KINDS["body_mass"])
    before = await person.everything()
    messages = [(person, NOON + timedelta(seconds=1)), (second, SEEN)]
    for phone, line in messages if cleaned_first else reversed(messages):
        assert await _gone_on(phone, "body_mass", line) == _answer(0, 1)
    assert await person.everything() == before


async def test_a_phone_that_had_it_before_the_line_may_have_cleaned_it_up(
    person: _Person,  # noqa: F811
) -> None:
    """The other phone moved the record past the line. This one never sent the new time."""
    second = _second_phone(person)
    await person.android("body_mass", [_reading(NOON - timedelta(days=3), 70, "r1")])
    await second.android("body_mass", KINDS["body_mass"])
    line = NOON - timedelta(days=1)
    assert await _gone_on(second, "body_mass", line) == _answer(0, 1)
    assert await _gone_on(person, "body_mass", line) == _answer(0, 1)
    assert [row[0] for row in await person.active("body.weight")] == [NOON]


@pytest.mark.parametrize("last_sender_first", [False, True])
@pytest.mark.parametrize("moved", [timedelta(0), timedelta(minutes=20)])
async def test_two_phones_with_different_values_of_one_record(
    person: _Person,  # noqa: F811
    moved: timedelta,
    last_sender_first: bool,
) -> None:
    second = _second_phone(person)
    await person.android("body_mass", KINDS["body_mass"])
    await second.android("body_mass", [_reading(NOON + moved, 72, "r1")])
    first, last = (second, person) if last_sender_first else (person, second)
    assert await _gone_on(first, "body_mass") == _answer(0, 1)
    assert await person.active("body.weight") == [(NOON + moved, 72.0, None)]
    assert await _gone_on(last, "body_mass") == _answer(1)
    assert await person.active("body.weight") == []
    await _look_at_all_uploads_again(person, person, second)
    assert await person.active("body.weight") == []


async def test_three_phones(person: _Person) -> None:  # noqa: F811
    second, third = _second_phone(person), _second_phone(person)
    third.phone = f"Tablet {person.owner.hex[:8]}"
    for phone in (person, second, third):
        await phone.android("step_count", KINDS["step_count"])
    for phone in (third, person):
        assert await _gone_on(phone, "step_count") == _answer(0, 1)
        assert await person.daily("activity.steps") != []
    assert await _gone_on(second, "step_count") == _answer(1)
    assert await person.daily("activity.steps") == []
    assert await _days(person) == {}


@pytest.mark.parametrize("phones", [2, 3])
async def test_an_old_phone_still_has_it_weeks_away(person: _Person, phones: int) -> None:  # noqa: F811
    """The record was moved twice. The old phone never heard of it."""
    old, last = _second_phone(person), person
    if phones == 3:
        last = _second_phone(person)
    for phone, days, value in ((old, 0, 70), (person, 25, 71), (last, 51, 72)):
        place = NOON + timedelta(days=days)
        await phone.android("body_mass", [_reading(place, value, "r1")])
    for phone in dict.fromkeys((last, person)):
        assert await _gone_on(phone, "body_mass") == _answer(0, 1)
        assert [row[1] for row in await person.active("body.weight")] == [72.0]
    assert await _gone_on(old, "body_mass") == _answer(1)
    assert await person.active("body.weight") == []


async def test_a_night_in_two_uploads(person: _Person) -> None:  # noqa: F811
    second = _second_phone(person)
    rest = NIGHT + timedelta(hours=4)
    for phone in (person, second):
        await phone.android("sleep_analysis", _in_a_row("r1", NIGHT, FOUR_HOURS), batch=0, of=2)
        await phone.android(
            "sleep_analysis", _in_a_row("r1", rest, FOUR_HOURS, first=4), batch=1, of=2
        )
    assert await _gone_on(person, "sleep_analysis") == _answer(0, 1)
    assert len(await person.active("sleep.stage")) == 8
    # Only the first half was put back: that is enough to keep the whole night.
    await person.android("sleep_analysis", _in_a_row("r1", NIGHT, FOUR_HOURS), batch=0, of=2)
    before = await person.everything()
    assert await _gone_on(second, "sleep_analysis") == _answer(0, 1)
    assert await person.everything() == before
    assert await _gone_on(person, "sleep_analysis", SEEN + timedelta(days=1)) == _answer(1)
    assert await person.active("sleep.stage") == []
    assert await person.nights() == []


async def test_both_halves_of_a_blood_pressure(person: _Person) -> None:  # noqa: F811
    second = _second_phone(person)
    halves = ["blood_pressure_systolic", "blood_pressure_diastolic"]
    for phone in (person, second):
        await phone.android(halves[0], [_reading(NOON, 120, "r1")])
        await phone.android(halves[1], [_reading(NOON, 80, "r1")])
    for phone, answer in ((person, _answer(0, 1)), (second, _answer(1))):
        assert await _delete(phone, halves, "r1", install=phone.install) == answer
    assert await person.active("blood_pressure.systolic") == []
    assert await person.active("blood_pressure.diastolic") == []


async def test_another_record_with_the_same_reading_keeps_it(
    person: _Person,  # noqa: F811
) -> None:
    second = _second_phone(person)
    await person.android("body_mass", [_reading(NOON, 70, "other")])
    alone = await person.everything()
    for phone in (person, second):
        await phone.android("body_mass", KINDS["body_mass"])
    assert await _gone_on(person, "body_mass") == _answer(0, 1)
    assert await _gone_on(second, "body_mass") == _answer(1)
    _same(await person.everything(), alone)


async def test_a_phone_that_never_sent_it_decides_nothing(person: _Person) -> None:  # noqa: F811
    second = _second_phone(person)
    await person.android("body_mass", KINDS["body_mass"])
    assert await _gone_on(second, "body_mass") == _answer(0, 1)
    assert await _gone_on(person, "body_mass") == _answer(1)


@pytest.mark.parametrize("metric", ["step_count", "body_mass", "heart_rate"])
async def test_an_iphone_keeps_its_rows(person: _Person, metric: str) -> None:  # noqa: F811
    second = _second_phone(person)
    same = {"date": _z(NOON), "qty": KINDS[metric][0]["qty"]}
    await person.iphone(metric, [same], source="An iPhone")
    # A heart rate without an id is one value with the phone's. When it comes back to the
    # iPhone, "captured_at" in its provenance is read from the stored upload.
    all_but = " - 'provenance'" if metric == "heart_rate" else ""
    values = f"SELECT (to_jsonb(t){all_but})::text FROM canonical_observations AS t "  # noqa: S608
    values += "WHERE owner_id = $1 AND status = 'active'"
    older = "SELECT to_jsonb(t)::text FROM {} AS t WHERE owner_id = $1 AND device_id IN "
    older += "(SELECT id FROM devices WHERE device_type = 'An iPhone') ORDER BY 1"
    asked = [values, *(older.format(name) for name in ("daily_activity", "quantity_samples"))]
    asked.append(older.format("heart_rate"))
    alone = [await person.rows(sql, person.owner) for sql in asked]
    assert len(alone[0]) == 1
    for phone in (person, second):
        await phone.android(metric, KINDS[metric])
    assert await _gone_on(person, metric) == _answer(0, 1)
    assert await _gone_on(second, metric) == _answer(1)
    assert [await person.rows(sql, person.owner) for sql in asked] == alone
