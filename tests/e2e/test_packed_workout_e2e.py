"""An old workout after Apple Health has put its single readings into one sample.

Apple Health does this some months after a workout. It deletes the single readings
and keeps one sample, which still holds every reading inside. The phone then sends
the deletions, and what the app makes of that one sample. Every number here is made up.
"""

import asyncio
import hashlib
import os
import secrets
from datetime import UTC, datetime, timedelta
from uuid import uuid4, uuid5

import asyncpg
import httpx
import pytest

BASE_URL = os.getenv("E2E_BASE_URL")
DATABASE_URL = os.getenv("E2E_DATABASE_URL")
pytestmark = [
    pytest.mark.e2e,
    pytest.mark.skipif(
        not BASE_URL or not DATABASE_URL, reason="requires the disposable e2e stack"
    ),
]

BEATS = [191 if index == 137 else 120 + index % 30 + (index < 66) for index in range(240)]
TOTAL = sum(BEATS)
AVERAGE = TOTAL // len(BEATS)
STEP = timedelta(seconds=5)
START = (datetime.now(UTC) - timedelta(days=121)).replace(microsecond=0)
END = START + STEP * (len(BEATS) - 1)


async def _query(sql, *args):
    connection = await asyncpg.connect(DATABASE_URL)
    try:
        return [dict(row) for row in await connection.fetch(sql, *args)]
    finally:
        await connection.close()


@pytest.fixture
def person():
    owner, key = uuid4(), secrets.token_hex(24)
    asyncio.run(
        _query(
            "INSERT INTO api_keys (key_hash, label, scope, owner_id) VALUES ($1, $2, $3, $4)",
            hashlib.sha256(key.encode()).hexdigest(),
            f"e2e-packed-{owner.hex[:8]}",
            "ingest",
            owner,
        )
    )
    return owner, key


def _sample(uid, value, start, end=None):
    return {
        "uuid": str(uid).upper(),
        "startDate": start.isoformat(),
        "endDate": (end or start).isoformat(),
        "qty": value,
        "unit": "count/min",
        "source": "Synthetic Test Watch",
    }


def _readings(name, late=timedelta()):
    return [
        _sample(name(index), bpm, START + late + STEP * index) for index, bpm in enumerate(BEATS)
    ]


def _single():
    return _readings(lambda index: uuid4())


def _opened(packed, late=timedelta()):
    """Every reading inside the packed sample, under its id, each with its own start."""
    return _readings(lambda index: packed, late)


def _opened_with_own_ids(packed):
    return _readings(lambda index: uuid5(packed, str(index)))


def _line(packed):
    return _sample(packed, AVERAGE, START, END)


def _push(key, samples=(), deletions=(), metric="heart_rate"):
    response = httpx.post(
        f"{BASE_URL}/api/v2/apple/batch",
        headers={"X-API-Key": key},
        timeout=45,
        json={
            "schema_version": 2,
            "metric": metric,
            "batch_index": 0,
            "total_batches": 1,
            "samples": list(samples),
            "deletions": [{"uuid": str(uid)} for uid in deletions],
        },
    )
    assert response.status_code == 200, response.text[:500]


def _push_without_ids(key, late=timedelta()):
    """What the app sent before version 1.7.2: no ids, no ends, the first server route."""
    samples = [
        {
            "date": (START + late + STEP * index).isoformat(),
            "qty": bpm,
            "source": "Synthetic Test Watch",
        }
        for index, bpm in enumerate(BEATS)
    ]
    response = httpx.post(
        f"{BASE_URL}/api/apple/batch",
        headers={"X-API-Key": key},
        timeout=45,
        json={"metric": "heart_rate", "batch_index": 0, "total_batches": 1, "samples": samples},
    )
    assert response.status_code in (200, 201, 202), response.text[:500]


def _ids(samples):
    return [sample["uuid"] for sample in samples]


def _held(owner):
    """(shown, their sum, highest, switched off) in both places a reading is kept."""
    places = {}
    for place, value in (("heart_rate", "bpm"), ("canonical_observations", "numeric_value")):
        row = asyncio.run(
            _query(
                f"SELECT count(*) FILTER (WHERE status = 'active') AS shown, "
                f"sum({value}) FILTER (WHERE status = 'active') AS total, "
                f"max({value}) FILTER (WHERE status = 'active') AS highest, "
                f"count(*) FILTER (WHERE status = 'superseded') AS off "
                f"FROM {place} WHERE owner_id = $1",
                owner,
            )
        )[0]
        places[place] = (
            row["shown"],
            round(float(row["total"] or 0)),
            round(float(row["highest"] or 0)),
            row["off"],
        )
    print("HSPACKED", places)
    return places


def _both(*held):
    return {"heart_rate": held, "canonical_observations": held}


def _shown(owner):
    return {place: held[:3] for place, held in _held(owner).items()}


EVERY = (240, TOTAL, 191)
ONE_LINE = (1, AVERAGE, AVERAGE)
TWICE = (480, 2 * TOTAL, 191)


def _after_the_loss(key):
    singles, packed = _single(), uuid4()
    _push(key, singles)
    _push(key, [_line(packed)], deletions=_ids(singles))
    return singles, packed


@pytest.mark.parametrize("together", [True, False])
def test_one_averaged_line_leaves_one_reading_and_the_rest_switched_off(person, together):
    owner, key = person
    singles, packed = _single(), uuid4()
    _push(key, singles)
    assert _held(owner) == _both(*EVERY, 0)
    if together:
        _push(key, [_line(packed)], deletions=_ids(singles))
    else:
        _push(key, deletions=_ids(singles))
        _push(key, [_line(packed)])
    assert _held(owner) == _both(*ONE_LINE, 240)


@pytest.mark.parametrize("order", ["together", "deletions first", "readings first"])
def test_the_opened_sample_takes_the_place_of_the_single_readings(person, order):
    owner, key = person
    singles, packed = _single(), uuid4()
    gone = _ids(singles)
    _push(key, singles)
    for _ in range(2):
        if order == "together":
            _push(key, _opened(packed), deletions=gone)
        elif order == "deletions first":
            _push(key, deletions=gone)
            _push(key, _opened(packed))
        else:
            _push(key, _opened(packed))
            _held(owner)
            _push(key, deletions=gone)
        assert _held(owner) == _both(*EVERY, 240)


def test_the_opened_readings_come_in_parts_with_the_same_deletions(person):
    owner, key = person
    singles, packed = _single(), uuid4()
    _push(key, singles)
    opened = _opened(packed)
    for part in range(0, len(opened), 100):
        _push(key, opened[part : part + 100], deletions=_ids(singles))
    assert _held(owner) == _both(*EVERY, 240)


def test_the_opened_sample_repairs_what_was_lost(person):
    owner, key = person
    _, packed = _after_the_loss(key)
    for _ in range(2):
        _push(key, _opened(packed))
        assert _held(owner) == _both(*EVERY, 240)


def test_the_averaged_line_stays_when_the_first_reading_starts_later(person):
    owner, key = person
    _, packed = _after_the_loss(key)
    late = timedelta(milliseconds=7)
    _push(key, _opened(packed, late))
    assert _shown(owner) == _both(241, TOTAL + AVERAGE, 191)


def test_a_sample_packed_a_second_time_replaces_the_first(person):
    owner, key = person
    singles, first, second = _single(), uuid4(), uuid4()
    _push(key, singles)
    _push(key, _opened(first), deletions=_ids(singles))
    _push(key, _opened(second), deletions=[first])
    assert _held(owner) == _both(*EVERY, 480)


def test_a_packed_sample_the_person_deletes_is_gone(person):
    owner, key = person
    singles, packed = _single(), uuid4()
    _push(key, singles)
    _push(key, _opened(packed), deletions=_ids(singles))
    _push(key, deletions=[packed])
    assert _shown(owner) == _both(0, 0, 0)


def test_own_ids_for_the_opened_readings_need_the_packed_id_deleted_too(person):
    owner, key = person
    _, packed = _after_the_loss(key)
    _push(key, _opened_with_own_ids(packed), deletions=[packed])
    assert _held(owner) == _both(*EVERY, 241)


@pytest.mark.parametrize("line_first", [True, False])
def test_readings_stored_without_an_id_then_the_opened_sample(person, line_first):
    """The charts' table takes the id over at the same instant: no doubles.

    canonical_observations keeps the row without an id beside the row with one. That is
    so today for every reading, see the last test of this group.
    """
    owner, key = person
    packed = uuid4()
    _push_without_ids(key)
    if line_first:
        _push(key, [_line(packed)], deletions=[uuid4() for _ in BEATS])
    _push(key, _opened(packed))
    assert _shown(owner) == {"heart_rate": EVERY, "canonical_observations": TWICE}


def test_readings_stored_without_an_id_meet_only_at_the_same_instant(person):
    owner, key = person
    _push_without_ids(key)
    _push(key, _opened(uuid4(), timedelta(milliseconds=7)))
    assert _shown(owner) == _both(*TWICE)


def test_ordinary_readings_with_ids_over_months_stored_without_ids(person):
    """Nothing packed here: a Backfill over months that an old app version sent."""
    owner, key = person
    _push_without_ids(key)
    _push(key, _single())
    assert _shown(owner) == {"heart_rate": EVERY, "canonical_observations": TWICE}


@pytest.mark.parametrize("deletions", ["kept back", "an earlier page", "a later page"])
def test_the_averaged_line_with_the_deletions_of_its_own_page_kept_back(person, deletions):
    """An app that sends the averaged line, but no deletion that comes in the same page.

    In the charts' table the line takes the place of the first reading, which starts at the
    same instant. canonical_observations keeps it beside them.
    """
    owner, key = person
    singles, packed = _single(), uuid4()
    _push(key, singles)
    if deletions == "an earlier page":
        _push(key, deletions=_ids(singles))
    _push(key, [_line(packed)])
    if deletions == "a later page":
        _push(key, deletions=_ids(singles))
    if deletions == "kept back":
        assert _held(owner) == {
            "heart_rate": (240, TOTAL - BEATS[0] + AVERAGE, 191, 1),
            "canonical_observations": (241, TOTAL + AVERAGE, 191, 0),
        }
        _push(key, _opened(packed), deletions=_ids(singles))
        assert _held(owner) == _both(*EVERY, 240)
    else:
        assert _held(owner) == _both(*ONE_LINE, 240)


def _energy(owner):
    row = asyncio.run(
        _query(
            "SELECT count(*) AS parts, round(sum(numeric_value)) AS total "
            "FROM canonical_observations WHERE owner_id = $1 AND status = 'active'",
            owner,
        )
    )[0]
    print("HSPACKED energy", row)
    return row["parts"], int(row["total"])


def test_parts_of_a_sum_count_twice_when_only_their_deletions_are_kept_back(person):
    owner, key = person
    packed = uuid4()

    def parts(name):
        return [
            _sample(name(), 10, START + STEP * index, START + STEP * (index + 1)) | {"unit": "kcal"}
            for index in range(20)
        ]

    singles = parts(uuid4)
    whole = _sample(packed, 200, START, START + STEP * 20) | {"unit": "kcal"}
    _push(key, singles, metric="active_energy_burned")
    assert _energy(owner) == (20, 200)
    _push(key, [whole], metric="active_energy_burned")
    assert _energy(owner) == (21, 400)
    _push(key, parts(lambda: packed), deletions=_ids(singles), metric="active_energy_burned")
    assert _energy(owner) == (20, 200)


def test_the_backfill_command_does_not_bring_the_single_readings_back(person, monkeypatch):
    from scripts.backfill_metric import run

    owner, key = person
    _after_the_loss(key)
    monkeypatch.setenv(
        "DATABASE_URL", DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://")
    )
    asyncio.run(run(wire_metric="heart_rate", dry_run=False, limit=200))
    assert _held(owner) == _both(*ONE_LINE, 240)


def test_a_workout_sent_again_with_one_averaged_reading_loses_its_highest(person):
    owner, key = person
    uid = str(uuid4()).upper()

    def workout(beats):
        return {
            "uuid": uid,
            "name": "Running",
            "start": START.isoformat(),
            "end": END.isoformat(),
            "startDate": START.isoformat(),
            "endDate": END.isoformat(),
            "duration": (END - START).total_seconds(),
            "source": "Synthetic Test Watch",
            "avgHeartRate": sum(beats) / len(beats),
            "maxHeartRate": max(beats),
            "heartRateData": [
                {"date": (START + STEP * index).isoformat(), "qty": bpm}
                for index, bpm in enumerate(beats)
            ],
        }

    def highest():
        rows = asyncio.run(_query("SELECT max_hr FROM workouts WHERE owner_id = $1", owner))
        print("HSPACKED workout", rows)
        return [round(row["max_hr"]) for row in rows]

    _push(key, [workout(BEATS)], metric="workouts")
    assert highest() == [191]
    _push(key, [workout([AVERAGE])], metric="workouts")
    assert highest() == [round(AVERAGE)]
    _push(key, [workout(BEATS)], metric="workouts")
    assert highest() == [191]
