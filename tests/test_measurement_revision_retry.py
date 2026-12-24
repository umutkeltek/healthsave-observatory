"""Only active-slot races may be retried; retries must preserve the transaction."""

from unittest.mock import AsyncMock, MagicMock

import asyncpg
import pytest
from server.api.ingest import _is_transient_write_error
from sqlalchemy.exc import DBAPIError, IntegrityError
from storage.timescale import measurements


def _unique_error(constraint: str) -> IntegrityError:
    original = asyncpg.UniqueViolationError("synthetic constraint conflict")
    original.constraint_name = constraint
    return IntegrityError("INSERT", {}, original)


def _session() -> tuple[AsyncMock, AsyncMock]:
    session = AsyncMock()
    savepoint = AsyncMock()
    session.begin_nested.return_value = savepoint
    result = MagicMock()
    result.mappings.return_value.all.return_value = []
    session.execute.return_value = result
    return session, savepoint


@pytest.fixture(autouse=True)
def one_week_holds_the_earlier_row(monkeypatch):
    """The search for the weeks to reconcile has its own savepoints, not counted here."""
    monkeypatch.setattr(
        measurements,
        "parts_holding",
        AsyncMock(return_value=["_timescaledb_internal._hyper_1_572_chunk"]),
    )


SAMPLE = {
    "date": "2026-09-25T08:43:00Z",
    "qty": 72,
    "uuid": "b7d59aba-04af-4bf4-84be-4ab5576d55b8",
}


@pytest.mark.asyncio
@pytest.mark.parametrize("constraint", ["uq_heart_rate", "_hyper_1_572_chunk_uq_heart_rate"])
async def test_active_slot_retry_is_bounded_and_exhaustion_is_transient(monkeypatch, constraint):
    writer = AsyncMock(side_effect=_unique_error(constraint))
    monkeypatch.setattr(measurements, "_execute_batch_insert_with_flags", writer)
    session, savepoint = _session()
    with pytest.raises(Exception) as raised:
        await measurements._ingest_dedicated(session, 24, "heart_rate", [SAMPLE])
    assert writer.await_count == 3
    assert savepoint.rollback.await_count == 3
    assert session.rollback.await_count == 0, "do not roll back the caller's canonical/audit work"
    assert _is_transient_write_error(raised.value), (
        "exhausted contention must not become permanent 422"
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "constraint", ["uq_heart_rate_source_uuid", "uq_hrv", "other_uq_heart_rate"]
)
async def test_unrelated_integrity_failure_is_never_retried(monkeypatch, constraint):
    error = _unique_error(constraint)
    writer = AsyncMock(side_effect=error)
    monkeypatch.setattr(measurements, "_execute_batch_insert_with_flags", writer)
    session, _ = _session()
    with pytest.raises(IntegrityError) as raised:
        await measurements._ingest_dedicated(session, 24, "heart_rate", [SAMPLE])
    assert raised.value is error
    assert writer.await_count == 1
    assert not _is_transient_write_error(error)


@pytest.mark.asyncio
async def test_retry_reconciles_again_after_rolling_back_only_savepoint(monkeypatch):
    writer = AsyncMock(side_effect=[_unique_error("_hyper_1_572_chunk_uq_heart_rate"), [True]])
    supersede = AsyncMock(return_value=[])
    monkeypatch.setattr(measurements, "_execute_batch_insert_with_flags", writer)
    monkeypatch.setattr(measurements, "_supersede_revised_source_uuids", supersede)
    session, savepoint = _session()
    result = await measurements._ingest_dedicated(session, 24, "heart_rate", [SAMPLE])
    assert result.accepted == 1
    assert writer.await_count == supersede.await_count == 2
    assert savepoint.rollback.await_count == 1
    assert savepoint.commit.await_count == 1
    assert session.rollback.await_count == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("wire_version", [1, 2])
async def test_exhausted_revision_contention_is_not_a_permanent_payload_rejection(wire_version):
    import server
    from server.api.v2_apple_batch import v2_apple_batch
    from storage.results import RetryableMeasurementConflict

    from tests.test_api_contract import (
        FakeSession,
        _assert_failed_receipt,
        _request_with_raising_plugin,
    )

    conflict = RetryableMeasurementConflict("synthetic concurrent revision retry exhaustion")
    request = _request_with_raising_plugin(conflict)
    if wire_version == 2:
        request.payload["schema_version"] = 2
        request.payload["samples"] = [
            {
                "uuid": SAMPLE["uuid"],
                "startDate": SAMPLE["date"],
                "endDate": SAMPLE["date"],
                "qty": 72,
                "unit": "count/min",
                "source": "Apple Watch Ultra",
            }
        ]
    session = FakeSession()
    with pytest.raises(RetryableMeasurementConflict) as raised:
        if wire_version == 2:
            await v2_apple_batch(request, None, session)
        else:
            await server.apple_batch(request, session)
    assert raised.value is conflict
    _assert_failed_receipt(session)


@pytest.mark.asyncio
@pytest.mark.parametrize("wire_version", [1, 2])
@pytest.mark.parametrize(
    "driver_error",
    [
        asyncpg.DeadlockDetectedError,
        asyncpg.SerializationError,
        asyncpg.OutOfMemoryError,
        asyncpg.DiskFullError,
        asyncpg.TooManyConnectionsError,
    ],
)
async def test_a_busy_or_full_database_is_retryable_not_bad_payload(wire_version, driver_error):
    import server
    from server.api.v2_apple_batch import v2_apple_batch

    from tests.test_api_contract import (
        FakeSession,
        _assert_failed_receipt,
        _request_with_raising_plugin,
    )

    error = DBAPIError("UPDATE", {}, driver_error("synthetic transaction contention"))
    request = _request_with_raising_plugin(error)
    if wire_version == 2:
        request.payload["schema_version"] = 2
        request.payload["samples"] = [
            {
                "uuid": SAMPLE["uuid"],
                "startDate": SAMPLE["date"],
                "endDate": SAMPLE["date"],
                "qty": 72,
                "unit": "count/min",
                "source": "Apple Watch Ultra",
            }
        ]
    session = FakeSession()
    with pytest.raises(DBAPIError) as raised:
        if wire_version == 2:
            await v2_apple_batch(request, None, session)
        else:
            await server.apple_batch(request, session)
    assert raised.value is error
    _assert_failed_receipt(session)


def test_unclassified_database_error_remains_nontransient():
    for error in (asyncpg.NotNullViolationError(), asyncpg.UniqueViolationError()):
        assert not _is_transient_write_error(DBAPIError("INSERT", {}, error))


@pytest.mark.asyncio
async def test_postwrite_eligibility_failure_rolls_back_and_has_same_bounded_budget(monkeypatch):
    writer = AsyncMock(return_value=[True])
    monkeypatch.setattr(measurements, "_execute_batch_insert_with_flags", writer)
    monkeypatch.setattr(
        measurements, "_retired_identity_is_superseded", AsyncMock(return_value=True)
    )
    session, savepoint = _session()
    with pytest.raises(Exception) as raised:
        await measurements._ingest_dedicated(session, 24, "heart_rate", [SAMPLE])
    assert writer.await_count == savepoint.rollback.await_count == 3
    assert savepoint.commit.await_count == session.rollback.await_count == 0
    assert _is_transient_write_error(raised.value)


@pytest.mark.asyncio
async def test_postwrite_eligibility_uses_complete_arbiter_identity():
    session, _ = _session()
    session.execute.return_value.first.return_value = None
    identity = {
        "owner_id": "00000000-0000-0000-0000-000000000001",
        "source_uuid": SAMPLE["uuid"],
        "time": SAMPLE["date"],
    }
    assert not await measurements._retired_identity_is_superseded(session, "heart_rate", [identity])
    sql, params = session.execute.await_args.args
    for key, value in identity.items():
        assert f"existing.{key} = incoming.{key}" in str(sql)
        assert params[key] == [value]


_SLEEP_ROW = {
    "device_id": 24,
    "start": "2026-08-01T22:30:00Z",
    "end": "2026-08-02T02:15:00Z",
    "total": 1,
    "deep": 1,
    "rem": 0,
    "light": 0,
    "awake": 0,
    "rr": None,
    "source_uuid": "b7d59aba-04af-4bf4-84be-4ab5576d55b8",
}


def _sleep_session(insert_error: BaseException) -> tuple[AsyncMock, AsyncMock]:
    """Reconcile statements succeed; every sleep_sessions INSERT raises."""
    session, savepoint = _session()

    async def execute(statement, params=None):
        if "INSERT INTO sleep_sessions" in str(statement):
            raise insert_error
        return MagicMock()

    session.execute.side_effect = execute
    return session, savepoint


@pytest.mark.asyncio
async def test_sleep_active_slot_race_is_bounded_and_transient():
    session, savepoint = _sleep_session(_unique_error("uq_sleep_sessions_device_start"))
    with pytest.raises(Exception) as raised:
        await measurements._upsert_sleep_session(session, dict(_SLEEP_ROW))
    assert savepoint.rollback.await_count == 3
    assert session.rollback.await_count == 0
    assert _is_transient_write_error(raised.value)


@pytest.mark.asyncio
async def test_sleep_unrelated_integrity_failure_is_never_retried():
    error = _unique_error("uq_sleep_sessions_source_uuid")
    session, savepoint = _sleep_session(error)
    with pytest.raises(IntegrityError) as raised:
        await measurements._upsert_sleep_session(session, dict(_SLEEP_ROW))
    assert raised.value is error
    assert savepoint.rollback.await_count == 1
