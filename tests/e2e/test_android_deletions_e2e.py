"""Records that a person deletes in Health Connect, as HealthSave for Android passes them on.

One message names the records of one kind. These tests send it over HTTP on real Postgres
and read the pages' numbers: a deleted record is gone from all of them, and everything the
server is not sure about stays.

Skipped unless ``E2E_BASE_URL`` + ``E2E_DATABASE_URL`` are set (``make e2e``).
"""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta
from pathlib import Path
from uuid import uuid4

import asyncpg
import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from storage.timescale.phone_uploads import note_uploads

from tests.e2e.test_android_numbers_e2e import (  # noqa: F401 - the fixture is used by name
    DATABASE_URL,
    FIT,
    NIGHT,
    NOON,
    SAMSUNG,
    _in_a_row,
    _Person,
    _reading,
    _settle_older_uploads,
    _z,
    person,
    pytestmark,
)

FIXTURE = Path(__file__).parents[1] / "fixtures" / "android" / "phone_deletions_batch.json"
SEEN = NOON - timedelta(days=80)
NOT_YET = {"received": 0, "removed": 0, "not_found": 0}


def _answer(removed: int, not_found: int = 0) -> dict[str, int]:
    return {"received": removed + not_found, "removed": removed, "not_found": not_found}


async def _delete(
    person: _Person,  # noqa: F811
    metrics: list[str] | str,
    *records: str,
    only_from: datetime | None = SEEN,
    install: str | None = None,
    **changed,
) -> dict:
    metrics = [metrics] if isinstance(metrics, str) else metrics
    times = {"only_from": _z(only_from)} if only_from else {}
    body = {
        "schema_version": 2,
        "metric": metrics[0] if metrics else "step_count",
        "batch_index": 0,
        "total_batches": 1,
        "client_platform": "android-health-connect",
        "client_schema_version": 1,
        "bridge_install_id": install or str(person.owner),
        "samples": [],
        "phone_deletions": {
            "metrics": metrics,
            "records": [{"id": record, **times} for record in records],
        },
        **changed,
    }
    answer = await person.post(body, "/api/v2/apple/batch")
    assert answer["status"] == "empty"
    return answer["phone_deletions"]


@pytest.mark.parametrize(
    ("metric", "canonical", "table"),
    [
        ("body_mass", "body.weight", "quantity_samples"),
        ("oxygen_saturation", "vital.blood_oxygen", "blood_oxygen"),
        ("body_temperature", "body.temperature", "body_temperature"),
    ],
)
async def test_a_deleted_reading_is_gone(
    person: _Person,  # noqa: F811
    metric: str,
    canonical: str,
    table: str,
) -> None:
    value = {"oxygen_saturation": 96, "body_temperature": 37}.get(metric, 70)
    later = NOON + timedelta(hours=1)
    await person.android(metric, [_reading(NOON, value, "r1"), _reading(later, value, "r2")])
    assert await _delete(person, metric, "r1", "nobody") == _answer(1, 1)
    assert [row[0] for row in await person.active(canonical)] == [later]
    assert await person.rows(
        f"SELECT time FROM {table} WHERE owner_id = $1",  # noqa: S608
        person.owner,
    ) == [(later,)]
    # Nothing is erased.
    assert await person.rows(
        "SELECT status FROM canonical_observations WHERE owner_id = $1 AND interval_start = $2",
        person.owner,
        NOON,
    ) == [("superseded",)]


async def test_the_apps_own_bytes_remove_both_halves_of_a_blood_pressure(
    person: _Person,  # noqa: F811
) -> None:
    message = json.loads(FIXTURE.read_text())
    record = message["phone_deletions"]["records"][0]["id"]
    at = datetime.fromisoformat("2026-11-20T08:00:00+00:00")
    await person.android("blood_pressure_systolic", [_reading(at, 120, record)])
    await person.android("blood_pressure_diastolic", [_reading(at, 80, record)])
    message["bridge_install_id"] = str(person.owner)
    answer = await person.post(message, "/api/v2/apple/batch")
    assert answer["phone_deletions"] == _answer(1, 1)
    assert await person.active("blood_pressure.systolic") == []
    assert await person.active("blood_pressure.diastolic") == []


@pytest.mark.parametrize("second_app", [FIT, SAMSUNG])
@pytest.mark.parametrize(
    ("metric", "table", "column"),
    [
        ("body_mass", "quantity_samples", "value"),
        ("step_count", "quantity_samples", "value"),
        ("oxygen_saturation", "blood_oxygen", "spo2_pct"),
        ("heart_rate", "heart_rate", "bpm"),
        ("workouts", "workouts", "duration_ms / 1000"),
    ],
)
async def test_the_older_tables_show_the_record_that_is_left(
    person: _Person,  # noqa: F811
    metric: str,
    table: str,
    column: str,
    second_app: str,
) -> None:
    """Two records that begin together share one row there: never the deleted number."""

    def one(name: str, value: int) -> dict:
        if metric != "workouts":
            return _reading(NOON, value, name)
        end = _z(NOON + timedelta(seconds=value))
        return {
            "name": "Running",
            "start": _z(NOON),
            "end": end,
            "duration": value,
            "provider_object_id": name,
        }

    async def older() -> list:
        return await person.rows(
            f"SELECT {column} FROM {table} WHERE owner_id = $1",  # noqa: S608
            person.owner,
        )

    await person.android(metric, [one("stays", 91)], app=FIT)
    await person.android(metric, [one("goes", 97)], app=second_app)
    assert await older() == [(97,)]
    assert await _delete(person, metric, "goes") == _answer(1)
    assert await older() == [(91,)]
    assert await _delete(person, metric, "stays") == _answer(1)
    assert await older() == []


async def test_a_deleted_night_is_gone_with_its_stages(person: _Person) -> None:  # noqa: F811
    parts = [(3, "Core"), (2, "Deep"), (3, "Core")]
    tomorrow = NIGHT + timedelta(days=1)
    await person.android(
        "sleep_analysis", _in_a_row("n1", NIGHT, parts) + _in_a_row("n2", tomorrow, parts)
    )
    assert len(await person.nights()) == 2
    assert await _delete(person, "sleep_analysis", "n1") == _answer(1)
    assert await person.nights() == [(tomorrow, 8.0, 2.0, 6.0)]
    assert len(await person.stages()) == 3
    assert len(await person.active("sleep.stage")) == 3


async def test_a_deleted_heart_rate_record_is_gone_with_every_sample(
    person: _Person,  # noqa: F811
) -> None:
    samples = [_reading(NOON + timedelta(minutes=i), 60 + i, f"h1#{i}") for i in range(3)]
    after = _reading(NOON + timedelta(hours=1), 70, "h2#0")
    await person.android("heart_rate", [*samples, after])
    assert await _delete(person, "heart_rate", "h1") == _answer(1)
    assert [row[1] for row in await person.active("vital.heart_rate")] == [70.0]
    assert await person.rows("SELECT bpm FROM heart_rate WHERE owner_id = $1", person.owner) == [
        (70,)
    ]


async def test_deleted_steps_leave_the_days_total(person: _Person) -> None:  # noqa: F811
    await person.android(
        "step_count",
        [_reading(NOON, 5000, "s1"), _reading(NOON + timedelta(hours=1), 300, "s2")],
    )
    assert await person.day_rows() == [(NOON.date(), 5300)]
    assert await _delete(person, "step_count", "s1") == _answer(1)
    assert await person.day_rows() == [(NOON.date(), 300)]
    assert await _delete(person, "step_count", "s2") == _answer(1)
    assert await person.day_rows() == []
    assert await person.daily("activity.steps") == []


async def test_a_deleted_workout_is_gone(person: _Person) -> None:  # noqa: F811
    run = {
        "name": "Running",
        "start": _z(NOON),
        "end": _z(NOON + timedelta(minutes=45)),
        "duration": 2700,
        "provider_object_id": "w1",
    }
    await person.android("workouts", [run])
    assert await _delete(person, "workouts", "w1") == _answer(1)
    assert await person.active("workout.session") == []
    assert (await person.everything())["workouts"] == []


async def test_what_health_connect_cleans_up_by_itself_stays(
    person: _Person,  # noqa: F811
) -> None:
    await person.android("body_mass", [_reading(NOON, 70, "r1")])
    answer = await _delete(person, "body_mass", "r1", only_from=NOON + timedelta(seconds=1))
    assert answer == _answer(0, 1)
    assert len(await person.active("body.weight")) == 1
    assert await _delete(person, "body_mass", "r1", only_from=NOON) == _answer(1)


async def test_a_night_that_begins_before_the_line_stays_whole(
    person: _Person,  # noqa: F811
) -> None:
    await person.android("sleep_analysis", _in_a_row("n1", NIGHT, [(3, "Core"), (2, "Deep")]))
    before = await person.everything()
    line = NIGHT + timedelta(hours=1)
    assert await _delete(person, "sleep_analysis", "n1", only_from=line) == _answer(0, 1)
    assert await person.everything() == before


async def test_a_record_that_a_second_phone_has_too_goes_with_the_second_deletion(
    person: _Person,  # noqa: F811
) -> None:
    first, second = str(person.owner), str(uuid4())
    await person.android("body_mass", [_reading(NOON, 70, "r1"), _reading(NIGHT, 71, "r2")])
    # The same reading from both is one stored value, now the second phone's.
    await _from_another_phone(person, second, "body_mass", [_reading(NOON, 70, "r1")])
    assert await _delete(person, "body_mass", "r1", install=first) == _answer(0, 1)
    assert len(await person.active("body.weight")) == 2
    assert await _delete(person, "body_mass", "r1", install=second) == _answer(1)
    assert [row[1] for row in await person.active("body.weight")] == [71.0]
    # The second phone never sent this one.
    assert await _delete(person, "body_mass", "r2", install=second) == _answer(0, 1)
    assert len(await person.active("body.weight")) == 1
    assert await _delete(person, "body_mass", "r2", install=first) == _answer(1)


async def _from_another_phone(
    person: _Person,  # noqa: F811
    install: str,
    metric: str,
    samples: list[dict],
) -> None:
    described = {"source": person.phone, "source_bundle_id": SAMSUNG}
    await person.post(
        {
            "metric": metric,
            "batch_index": 0,
            "total_batches": 1,
            "client_platform": "android-health-connect",
            "client_schema_version": 1,
            "bridge_install_id": install,
            "samples": [{**described, **sample} for sample in samples],
        }
    )


async def test_a_reading_that_comes_again_counts_again(person: _Person) -> None:  # noqa: F811
    for metric, canonical in (("body_mass", "body.weight"), ("step_count", "activity.steps")):
        reading = _reading(NOON, 70, "r1")
        await person.android(metric, [reading])
        before = await person.everything()
        assert await _delete(person, metric, "r1") == _answer(1)
        assert await person.active(canonical) == []
        await person.android(metric, [reading])
        assert await person.everything() == before


async def test_the_same_message_again_changes_nothing(person: _Person) -> None:  # noqa: F811
    await person.android("body_mass", [_reading(NOON, 70, "r1")])
    assert await _delete(person, "body_mass", "r1", "r2") == _answer(1, 1)
    assert await _delete(person, "body_mass", "r1", "r2") == _answer(1, 1)
    # Entered again since: the late second copy of the message must not take it away.
    await person.android("body_mass", [_reading(NOON, 70, "r1"), _reading(NIGHT, 71, "r2")])
    assert await _delete(person, "body_mass", "r1", "r2") == _answer(1, 1)
    assert len(await person.active("body.weight")) == 2
    # A deletion of its own, seen later.
    later = SEEN + timedelta(days=1)
    assert await _delete(person, "body_mass", "r1", "r2", only_from=later) == _answer(2)
    assert await person.active("body.weight") == []


async def test_what_cannot_be_read_is_not_counted(person: _Person) -> None:  # noqa: F811
    await person.android("body_mass", [_reading(NOON, 70, "r1")])
    assert await _delete(person, "body_mass", "r1", only_from=None) == NOT_YET
    assert await _delete(person, [], "r1") == NOT_YET
    assert await _delete(person, "body_mass", "r1", client_platform="ios") == NOT_YET
    assert await _delete(person, "body_mass", "r1", bridge_install_id=None) == NOT_YET
    assert await _delete(person, "body_mass", *(f"r{i}" for i in range(1001))) == NOT_YET
    odd = {
        "metrics": ["body_mass"],
        "records": [
            {"id": "r1", "only_from": "yesterday"},
            {"id": "r1"},
            {"only_from": _z(SEEN)},
            "r1",
            {"id": "r9", "only_from": _z(SEEN)},
        ],
    }
    assert await _delete(person, "body_mass", phone_deletions=odd) == _answer(0, 1)
    for block in (None, [], "r1", {"metrics": "body_mass", "records": {}}):
        assert await _delete(person, "body_mass", phone_deletions=block) == NOT_YET
    assert len(await person.active("body.weight")) == 1


async def test_only_a_number_marks_a_part_of_a_record(person: _Person) -> None:  # noqa: F811
    at = [NOON + timedelta(hours=i) for i in range(4)]
    ids = ["r1#x", "r1#1#2", "r12", "r1"]
    await person.android(
        "body_mass", [_reading(t, 70, id_) for t, id_ in zip(at, ids, strict=True)]
    )
    assert await _delete(person, "body_mass", "r1") == _answer(1)
    assert [row[0] for row in await person.active("body.weight")] == at[:3]


async def test_another_kind_with_the_same_id_stays(person: _Person) -> None:  # noqa: F811
    await person.android("body_mass", [_reading(NOON, 70, "r1")])
    await person.android("height", [_reading(NOON, 180, "r1")])
    assert await _delete(person, "body_mass", "r1") == _answer(1)
    assert len(await person.active("body.height")) == 1


async def test_a_deletion_waits_for_the_older_uploads(person: _Person) -> None:  # noqa: F811
    person.older_server = True
    await person.android("body_mass", [_reading(NOON, 70, "r1")])
    await person.android("body_mass", [_reading(NOON, 71, "r1")])
    person.older_server = False
    await person.rows("UPDATE phone_record_progress SET caught_up = FALSE, settled_until = 0")
    assert await _delete(person, "body_mass", "r1") == NOT_YET
    assert len(await person.active("body.weight")) == 2
    await _settle_older_uploads()
    assert [row[1] for row in await person.active("body.weight")] == [71.0]
    # The message that waited lies among the kept uploads, and nobody reads it from there.
    assert await _delete(person, "body_mass", "r1") == _answer(1)
    await person.rows("UPDATE phone_record_progress SET caught_up = FALSE, settled_until = 0")
    await _settle_older_uploads()
    assert await person.active("body.weight") == []


async def test_a_busy_home_does_not_hold_a_deletion_back(person: _Person) -> None:  # noqa: F811
    """Others send more than a waiting phone can wait for. The server reads it by itself."""
    await person.android("body_mass", [_reading(NOON, 70, "r1")])
    sent_by_others = await person.rows(
        "INSERT INTO raw_ingestion_log (source_type, raw_payload, processed) "
        'SELECT \'healthsave\', \'{"metric": "height", "samples": []}\'::jsonb, TRUE '
        "FROM generate_series(1, 2000) RETURNING id"
    )
    try:
        for _ in range(120):
            behind = await person.rows(
                "SELECT count(*) FROM raw_ingestion_log WHERE id > COALESCE("
                "(SELECT noted_until FROM phone_uploads_noted WHERE owner_id = $1), 0)",
                person.owner,
            )
            if behind[0][0] <= 100:
                break
            await asyncio.sleep(0.5)
        # The first question is answered: nobody asked before it.
        assert await _delete(person, "body_mass", "r1") == _answer(1)
    finally:
        # The person of the next test is new, and would have to wait for them as well.
        await person.rows(
            "DELETE FROM raw_ingestion_log WHERE id = ANY($1::bigint[])",
            [row[0] for row in sent_by_others],
        )
    assert await person.active("body.weight") == []


async def _note_uploads(person: _Person) -> None:  # noqa: F811
    engine = create_async_engine(DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://"))
    try:
        await note_uploads(async_sessionmaker(engine, expire_on_commit=False), person.owner, 0)
    finally:
        await engine.dispose()


async def _somebody_waits_for_a_receipt(conn: asyncpg.Connection) -> None:
    for _ in range(200):
        if await conn.fetchval(
            "SELECT EXISTS (SELECT 1 FROM pg_locks WHERE NOT granted "
            "AND relation = 'healthsave_sync_receipts'::regclass)"
        ):
            return
        await asyncio.sleep(0.05)
    raise AssertionError("the upload did not get to its receipt")


async def test_an_upload_is_its_persons_from_the_first_moment(
    person: _Person,  # noqa: F811
) -> None:
    """Sent without a key, and the list is read just before the receipt is written."""
    await person.android("oxygen_saturation", [_reading(NOON - timedelta(hours=1), 97, "old")])
    conn = await asyncpg.connect(DATABASE_URL)
    try:
        await conn.execute("BEGIN; LOCK TABLE healthsave_sync_receipts IN SHARE MODE")
        upload = asyncio.create_task(
            person.android("oxygen_saturation", [_reading(NOON, 96, "r1")])
        )
        await _somebody_waits_for_a_receipt(conn)
        noting = asyncio.create_task(_note_uploads(person))
        await asyncio.wait([noting], timeout=2)
        await conn.execute("COMMIT")
        await asyncio.gather(upload, noting)
    finally:
        await conn.close()
    assert await _delete(person, "oxygen_saturation", "r1") == _answer(1)
    assert [row[0] for row in await person.active("vital.blood_oxygen")] == [
        NOON - timedelta(hours=1)
    ]


async def test_the_same_reading_of_another_record_stays(person: _Person) -> None:  # noqa: F811
    """Two apps wrote down one weighing. It is one stored value, the later record's."""
    await person.android("body_mass", [_reading(NOON, 70, "a")])
    alone = await person.everything()
    await person.android("body_mass", [_reading(NOON, 70, "b")], app=SAMSUNG)
    assert await _delete(person, "body_mass", "b") == _answer(1)
    assert await person.everything() == alone
    # It is the first record's again, so that one can be corrected and deleted.
    await person.android("body_mass", [_reading(NOON, 72, "a")])
    assert [row[1] for row in await person.active("body.weight")] == [72.0]
    assert await _delete(person, "body_mass", "a") == _answer(1)
    assert await person.active("body.weight") == []


async def test_a_reading_goes_when_no_record_holds_it_any_more(
    person: _Person,  # noqa: F811
) -> None:
    await person.android("body_mass", [_reading(NOON, 70, "a"), _reading(NIGHT, 60, "c")])
    await person.android("body_mass", [_reading(NOON, 70, "b"), _reading(NIGHT, 60, "d")])
    # The value is stored under the second record by now, and the first one held it too.
    assert await _delete(person, "body_mass", "a") == _answer(1)
    assert [row[1] for row in await person.active("body.weight")] == [60.0, 70.0]
    await person.android("body_mass", [_reading(NIGHT, 61, "c")])
    assert await _delete(person, "body_mass", "b", "d") == _answer(2)
    assert [row[1] for row in await person.active("body.weight")] == [61.0]


async def test_a_reading_stays_with_the_record_that_was_only_cleaned_up(
    person: _Person,  # noqa: F811
) -> None:
    """Health Connect dropped the one record for its age, and the person deleted the other."""
    for minute, together in enumerate((False, True)):
        at = NOON + timedelta(minutes=minute)
        old, new = f"old{minute}", f"new{minute}"
        await person.android("body_mass", [_reading(at, 70, old)])
        await person.android("body_mass", [_reading(at, 70, new)])
        line = {"only_from": _z(at + timedelta(days=1))}
        if together:
            both = [{"id": old, **line}, {"id": new, "only_from": _z(SEEN)}]
            block = {"metrics": ["body_mass"], "records": both}
            assert await _delete(person, "body_mass", phone_deletions=block) == _answer(1, 1)
        else:
            assert await _delete(
                person, "body_mass", old, only_from=at + timedelta(days=1)
            ) == _answer(0, 1)
            assert await _delete(person, "body_mass", new) == _answer(1)
        assert len(await person.active("body.weight")) == minute + 1


async def test_the_same_steps_of_two_apps_keep_the_days_total(
    person: _Person,  # noqa: F811
) -> None:
    await person.android("step_count", [_reading(NOON, 5000, "a")])
    alone = await person.everything()
    await person.android("step_count", [_reading(NOON, 5000, "b")], app=SAMSUNG)
    assert await _delete(person, "step_count", "b") == _answer(1)
    assert await person.everything() == alone


@pytest.mark.parametrize(
    ("metric", "canonical"),
    [("body_mass", "body.weight"), ("heart_rate", "vital.heart_rate")],
)
async def test_the_same_reading_of_an_iphone_app_stays(
    person: _Person,  # noqa: F811
    metric: str,
    canonical: str,
) -> None:
    reading = {"date": _z(NOON), "qty": 70}
    await person.iphone(metric, [reading], source="A scale")
    alone = await person.everything()
    await person.android(metric, [{**reading, "provider_object_id": "r1"}])
    assert await _delete(person, metric, "r1") == _answer(1)
    assert [row[1] for row in await person.active(canonical)] == [70.0]
    assert (await person.everything())["values"] == alone["values"]


async def test_an_iphone_with_the_same_name_keeps_everything(
    person: _Person,  # noqa: F811
) -> None:
    await person.android("body_mass", [_reading(NOON, 70, "r1")])
    await person.iphone("body_mass", [{"date": _z(NOON + timedelta(hours=1)), "qty": 71}])
    assert await _delete(person, "body_mass", "r1") == _answer(0, 1)
    assert len(await person.active("body.weight")) == 2
