"""The back-fill command leaves every reading as Apple Health last had it."""

import asyncio
import hashlib
import os
import secrets
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import asyncpg
import httpx
import pytest

BASE_URL = os.getenv("E2E_BASE_URL")
DATABASE_URL = os.getenv("E2E_DATABASE_URL")
RMSSD = "heart_rate_variability_rmssd"
SDNN = "heart_rate_variability"
pytestmark = [
    pytest.mark.e2e,
    pytest.mark.skipif(
        not BASE_URL or not DATABASE_URL, reason="requires the disposable e2e stack"
    ),
]


_people = set()


@pytest.fixture(autouse=True)
def only_the_people_of_this_test(monkeypatch):
    """The command looks through every stored upload once for each person. All e2e tests share one
    database, so it did that for the people of all earlier tests too: 6 seconds each time."""
    from scripts import backfill_metric

    everyone = backfill_metric.ingest_owner_ids
    _people.clear()

    async def ours(session):
        return _people & await everyone(session)

    monkeypatch.setattr(backfill_metric, "ingest_owner_ids", ours)


async def _query(sql, *args):
    connection = await asyncpg.connect(DATABASE_URL)
    try:
        return [dict(row) for row in await connection.fetch(sql, *args)]
    finally:
        await connection.close()


def _person():
    owner, key = uuid4(), secrets.token_hex(24)
    asyncio.run(
        _query(
            "INSERT INTO api_keys (key_hash, label, scope, owner_id) VALUES ($1, $2, $3, $4)",
            hashlib.sha256(key.encode()).hexdigest(),
            f"e2e-backfill-{owner.hex[:8]}",
            "ingest",
            owner,
        )
    )
    _people.add(owner)
    return owner, key


def _sample(at, value, *, uid=None):
    stamp = at.isoformat()
    return {
        "uuid": uid or str(uuid4()).upper(),
        "date": stamp,
        "startDate": stamp,
        "endDate": stamp,
        "qty": value,
        "unit": "ms",
        "source": "Synthetic Test Watch",
    }


def _push(key, *samples, deletions=(), metric=RMSSD):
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
            "deletions": [{"uuid": uid} for uid in deletions],
        },
    )
    assert response.status_code == 200, response.text[:500]


def _forget_shown_readings(owner):
    """As a server before 1.5.3 left them: stored, with no canonical row and no name."""
    asyncio.run(
        _query(
            "DELETE FROM canonical_observations "
            "WHERE owner_id = $1 AND metric_id = 'vital.hrv_rmssd'",
            owner,
        )
    )
    asyncio.run(
        _query(
            "UPDATE quantity_samples SET source_uuid = NULL, source_id = 'Synthetic Test Watch' "
            "WHERE owner_id = $1",
            owner,
        )
    )


def _backfill(monkeypatch, *, dry_run=False, limit=200):
    from scripts.backfill_metric import run

    monkeypatch.setenv(
        "DATABASE_URL", DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://")
    )
    return asyncio.run(run(wire_metric=RMSSD, dry_run=dry_run, limit=limit))


def _shown(owner):
    rows = asyncio.run(
        _query(
            "SELECT metric_id, status, numeric_value FROM canonical_observations "
            "WHERE owner_id = $1 ORDER BY metric_id, interval_start, numeric_value",
            owner,
        )
    )
    return [(row["metric_id"], row["status"], row["numeric_value"]) for row in rows]


def _projected(owner):
    rows = asyncio.run(
        _query("SELECT value FROM quantity_samples WHERE owner_id = $1 ORDER BY time", owner)
    )
    return [row["value"] for row in rows]


def _day(days):
    return (datetime.now(UTC) - timedelta(days=days)).replace(microsecond=0)


@pytest.mark.parametrize("limit", [1, 200])
@pytest.mark.parametrize("before_153", [False, True])
def test_a_reading_added_again_after_its_deletion_stays_on(monkeypatch, before_153, limit):
    owner, key = _person()
    sample = _sample(_day(30), 41)
    _push(key, sample)
    _push(key, deletions=[sample["uuid"]])
    _push(key, sample)
    if before_153:
        _forget_shown_readings(owner)
    else:
        assert _shown(owner) == [("vital.hrv_rmssd", "active", 41)]
    for turn in ("first run", "second run"):
        _backfill(monkeypatch, limit=limit)
        assert (turn, _shown(owner)) == (turn, [("vital.hrv_rmssd", "active", 41)])
        assert (turn, _projected(owner)) == (turn, [41])


@pytest.mark.parametrize("spelling", [str.upper, str.lower])
def test_a_deleted_reading_goes_from_every_place(monkeypatch, spelling):
    owner, key = _person()
    gone, stays = _sample(_day(31), 42), _sample(_day(32), 43)
    _push(key, gone, stays)
    _forget_shown_readings(owner)
    _push(key, deletions=[spelling(gone["uuid"])])
    assert _projected(owner) == [43, 42]
    _backfill(monkeypatch)
    assert (_shown(owner), _projected(owner)) == (
        [("vital.hrv_rmssd", "active", 43), ("vital.hrv_rmssd", "superseded", 42)],
        [43],
    )


def test_no_other_metric_is_touched(monkeypatch):
    owner, key = _person()
    neighbour = _sample(_day(33), 50)
    _push(key, _sample(_day(33), 44))
    _push(key, deletions=[neighbour["uuid"]])
    _push(key, neighbour, metric=SDNN)
    before = _shown(owner)
    assert before == [("vital.hrv_rmssd", "active", 44), ("vital.hrv_sdnn", "active", 50)]
    _backfill(monkeypatch)
    assert _shown(owner) == before


@pytest.mark.parametrize("newer_reading", [False, True])
def test_a_reading_the_old_command_switched_off_comes_back(monkeypatch, newer_reading):
    """Version 1.5.3 switched it off, and the update to 1.9.1 then took its value out."""
    owner, key = _person()
    peer, peer_key = _person()
    at = _day(35)
    sample, deleted_last = _sample(at, 45), _sample(_day(36), 46)
    for who in (key, peer_key):
        _push(who, sample, deleted_last)
        _push(who, deletions=[sample["uuid"], deleted_last["uuid"]])
        _push(who, sample)
    if newer_reading:
        _push(key, _sample(at, 47))
    asyncio.run(
        _query(
            "UPDATE canonical_observations SET status = 'superseded' "
            "WHERE owner_id = $1 AND source_record_uid = $2",
            owner,
            sample["uuid"],
        )
    )
    if not newer_reading:
        asyncio.run(_query("DELETE FROM quantity_samples WHERE owner_id = $1", owner))
    peer_before = (_shown(peer), _projected(peer))

    off = (_shown(owner), _projected(owner))
    assert _backfill(monkeypatch, dry_run=True)["switched_back_on"] == 1
    assert (_shown(owner), _projected(owner)) == off

    assert _backfill(monkeypatch)["switched_back_on"] == 1
    later = [("vital.hrv_rmssd", "active", 47)] if newer_reading else []
    right = (
        [("vital.hrv_rmssd", "superseded", 46), ("vital.hrv_rmssd", "active", 45), *later],
        [47 if newer_reading else 45],
    )
    assert (_shown(owner), _projected(owner)) == right
    assert (_shown(peer), _projected(peer)) == peer_before
    again = _backfill(monkeypatch)
    assert (again["switched_back_on"], again["switched_off"], again["rows_added"]) == (0, 0, 0)
    assert (_shown(owner), _projected(owner)) == right


def test_a_reading_deleted_in_the_upload_that_brought_it_stays_off(monkeypatch):
    owner, key = _person()
    sample = _sample(_day(37), 48)
    _push(key, sample)
    _push(key, deletions=[sample["uuid"]])
    _push(key, sample, deletions=[sample["uuid"]])
    for _ in range(2):
        _backfill(monkeypatch)
        assert (_shown(owner), _projected(owner)) == ([("vital.hrv_rmssd", "superseded", 48)], [])


def test_a_reading_the_old_command_left_half_done_gets_its_value_back(monkeypatch):
    """The old command was stopped after the deletion, before the reading came again."""
    owner, key = _person()
    sample = _sample(_day(38), 49)
    _push(key, sample)
    _push(key, deletions=[sample["uuid"]])
    _push(key, sample)
    asyncio.run(
        _query(
            "UPDATE canonical_observations SET status = 'superseded', "
            "provenance = jsonb_set(provenance, '{raw_payload_ref}', to_jsonb(("
            "  SELECT min(raw.id)::text FROM raw_ingestion_log AS raw "
            "  JOIN healthsave_sync_receipts AS receipt ON receipt.raw_log_id = raw.id "
            "  WHERE receipt.owner_id = $1))) WHERE owner_id = $1",
            owner,
        )
    )
    asyncio.run(_query("DELETE FROM quantity_samples WHERE owner_id = $1", owner))
    for _ in range(2):
        _backfill(monkeypatch)
        assert (_shown(owner), _projected(owner)) == ([("vital.hrv_rmssd", "active", 49)], [49])


def test_a_reading_that_came_back_at_another_time_keeps_its_value(monkeypatch):
    owner, key = _person()
    first = _sample(_day(39), 51)
    _push(key, first)
    _push(key, deletions=[first["uuid"]])
    _push(key, _sample(_day(39) + timedelta(seconds=1), 52, uid=first["uuid"]))
    right = ([("vital.hrv_rmssd", "superseded", 51), ("vital.hrv_rmssd", "active", 52)], [52])
    assert (_shown(owner), _projected(owner)) == right
    for _ in range(2):
        _backfill(monkeypatch)
        assert (_shown(owner), _projected(owner)) == right


@pytest.mark.parametrize("sent_as", ["another metric", "nobody"])
def test_a_later_deletion_the_command_cannot_place_keeps_a_reading_off(monkeypatch, sent_as):
    owner, key = _person()
    sample = _sample(_day(40), 53)
    _push(key, deletions=[sample["uuid"]])
    _push(key, sample)
    _push(key, deletions=[sample["uuid"]], metric=SDNN if sent_as == "another metric" else RMSSD)
    if sent_as == "nobody":
        asyncio.run(
            _query(
                "DELETE FROM healthsave_sync_receipts WHERE raw_log_id = ("
                "  SELECT max(raw_log_id) FROM healthsave_sync_receipts WHERE owner_id = $1)",
                owner,
            )
        )
    asyncio.run(
        _query("UPDATE canonical_observations SET status = 'superseded' WHERE owner_id = $1", owner)
    )
    asyncio.run(_query("DELETE FROM quantity_samples WHERE owner_id = $1", owner))
    _backfill(monkeypatch)
    assert (_shown(owner), _projected(owner)) == ([("vital.hrv_rmssd", "superseded", 53)], [])


def test_the_last_of_two_readings_in_one_upload_keeps_the_place(monkeypatch):
    owner, key = _person()
    at = _day(41)
    back, last = _sample(at, 54), _sample(at, 55)
    _push(key, back)
    _push(key, deletions=[back["uuid"]])
    _push(key, back, last)
    assert _projected(owner) == [55]
    asyncio.run(
        _query(
            "UPDATE canonical_observations SET status = 'superseded' "
            "WHERE owner_id = $1 AND source_record_uid = $2",
            owner,
            back["uuid"],
        )
    )
    for _ in range(2):
        _backfill(monkeypatch)
        assert (_shown(owner), _projected(owner)) == (
            [("vital.hrv_rmssd", "active", 54), ("vital.hrv_rmssd", "active", 55)],
            [55],
        )
