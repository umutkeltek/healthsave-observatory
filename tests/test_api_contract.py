"""HealthSave client compatibility checks."""

from __future__ import annotations

import asyncio
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID

import pytest
from fastapi import HTTPException
from sqlalchemy.exc import (
    DataError,
    DisconnectionError,
    IntegrityError,
    InterfaceError,
    OperationalError,
    ProgrammingError,
)
from sqlalchemy.exc import TimeoutError as SQLAlchemyTimeoutError

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import server  # noqa: E402
from analysis.config import AnalysisConfig  # noqa: E402


def _explode_batched_params(params: dict) -> list[dict]:
    """Decode bound batches back into the rows PostgreSQL receives."""
    if set(params) == {"records"}:
        return json.loads(params["records"])
    if isinstance(params.get("owner_id"), list):
        return [
            dict(zip(params, values, strict=True)) for values in zip(*params.values(), strict=True)
        ]
    column_to_values: dict[str, dict[int, object]] = {}
    for key, value in params.items():
        if "_" in key:
            column, _, index = key.rpartition("_")
            if index.isdigit():
                column_to_values.setdefault(column, {})[int(index)] = value
                continue
        # Already a named bind — leave it untouched; tests treat single-row
        # params as one logical row.
        return [dict(params)]
    if not column_to_values:
        return [dict(params)]
    row_count = max(len(values) for values in column_to_values.values())
    rows = []
    for i in range(row_count):
        rows.append({col: values.get(i) for col, values in column_to_values.items()})
    return rows


class FakeResult:
    def __init__(self, row=None, rows=None, scalar_value=1):
        self.row = row
        self.rows = rows if rows is not None else ([] if row is None else [row])
        self.scalar_value = scalar_value

    def fetchone(self):
        return self.row

    def first(self):
        return self.row

    def all(self):
        return self.rows

    def mappings(self):
        return self

    def scalar(self):
        return self.scalar_value

    def scalars(self):
        return self


class FakeSession:
    def __init__(self):
        self.calls: list[tuple[str, dict]] = []
        self.committed = False
        self.rolled_back = False

    async def execute(self, statement, params=None):
        sql = " ".join(str(statement).split())
        self.calls.append((sql, params or {}))
        if (
            "INSERT INTO healthsave_sync_receipts" in sql
            and "'processing'" in sql
            and "RETURNING payload_hash" in sql
        ):
            return FakeResult(
                row={
                    "payload_hash": (params or {}).get("payload_hash"),
                    "status": "processing",
                    "response_payload": None,
                }
            )
        if sql.startswith("UPDATE healthsave_sync_receipts") and "status = 'processing'" in sql:
            return FakeResult(row=(1,))
        if sql.startswith("SELECT id FROM devices"):
            return FakeResult(row=(1,))
        if sql.startswith("SELECT count(*)"):
            return FakeResult(row=(0, None, None))
        return FakeResult()

    async def begin_nested(self):
        return FakeSession()

    async def commit(self):
        self.committed = True

    async def rollback(self):
        self.rolled_back = True

    def insert_params_for(self, table_name: str) -> dict | None:
        needle = f"INSERT INTO {table_name}"
        for sql, params in self.calls:
            if needle in sql:
                if table_name == "healthsave_sync_receipts" and "'processing'" in sql:
                    continue
                rows = _explode_batched_params(params)
                return rows[0] if rows else None
        return None

    def all_insert_params_for(self, table_name: str) -> list[dict]:
        needle = f"INSERT INTO {table_name}"
        rows: list[dict] = []
        for sql, params in self.calls:
            if needle in sql:
                if table_name == "healthsave_sync_receipts" and "'processing'" in sql:
                    continue
                rows.extend(_explode_batched_params(params))
        return rows


class StorageBreakdownSession(FakeSession):
    def __init__(self, insert_flags: list[bool]):
        super().__init__()
        self.insert_flags = list(insert_flags)

    async def execute(self, statement, params=None):
        sql = " ".join(str(statement).split())
        self.calls.append((sql, params or {}))
        if "healthsave_sync_receipts" in sql:
            return await FakeSession.execute(self, statement, params)
        if "INSERT INTO heart_rate" in sql:
            batch_size = len(_explode_batched_params(params or {}))
            rows = [{"inserted_new": bool(self.insert_flags.pop(0))} for _ in range(batch_size)]
            return FakeResult(rows=rows)
        if sql.startswith("SELECT id FROM devices"):
            return FakeResult(row=(1,))
        if sql.startswith("SELECT count(*)"):
            return FakeResult(row=(0, None, None))
        return FakeResult()


class FailingStatusSession(FakeSession):
    async def execute(self, statement, params=None):
        sql = " ".join(str(statement).split())
        self.calls.append((sql, params or {}))
        if sql.startswith("SELECT count(*)"):
            raise RuntimeError("database is unavailable")
        return await super().execute(statement, params)


class FakeRequest:
    def __init__(self, payload: dict, headers: dict | None = None):
        self.payload = payload
        self.headers = headers or {}

    async def json(self):
        return self.payload


@pytest.mark.asyncio
async def test_activity_summaries_keep_bundled_fields_after_canonical_projection():
    session = FakeSession()
    request = FakeRequest(
        {
            "metric": "activity_summaries",
            "samples": [
                {
                    "aggregation": "day_total",
                    "localDate": "2026-10-06",
                    "date": "2026-10-06T00:00:00Z",
                    "startDate": "2026-10-06T00:00:00Z",
                    "endDate": "2026-10-07T00:00:00Z",
                    "activeEnergyBurned": 412,
                    "appleExerciseTime": 31,
                    "appleStandHours": 10,
                    "units": {
                        "activeEnergyBurned": "kcal",
                        "appleExerciseTime": "min",
                        "appleStandHours": "count",
                    },
                }
            ],
        }
    )

    result = await server.apple_batch(request, session)

    canonical = next(
        params for sql, params in session.calls if "INSERT INTO canonical_observations" in sql
    )
    assert {row["metric_id"] for row in canonical} == {
        "activity.active_energy",
        "activity.exercise_minutes",
    }
    daily = session.insert_params_for("daily_activity")
    assert daily is not None
    assert daily.get("active_calories") == 412
    assert daily.get("active_minutes") == 31
    assert daily.get("stand_hours") == 10
    assert result["records"] == 1


class BodyAwareFakeRequest(FakeRequest):
    """Request double that exposes the exact bytes sent on the wire."""

    def __init__(self, payload: dict, body: bytes, headers: dict | None = None):
        super().__init__(payload, headers)
        self._body = body

    async def body(self) -> bytes:
        return self._body


class InvalidJsonRequest(FakeRequest):
    async def json(self):
        raise json.JSONDecodeError("Expecting value", "not json at all", 0)


class FakeBackgroundTasks:
    def __init__(self):
        self.tasks = []

    def add_task(self, func, *args, **kwargs):
        self.tasks.append((func, args, kwargs))


class FakeAnalysisEngine:
    async def run_anomaly_check(self):
        return 1


class FailingAppleHealthPlugin:
    async def ingest(self, payload):
        raise RuntimeError("forced ingest failure")


class RaisingPlugin:
    def __init__(self, exc):
        self._exc = exc

    async def ingest(self, payload):
        raise self._exc


class FailingCanonicalRepository:
    async def insert_many(self, session, observations):
        raise RuntimeError("canonical write failed")


def _request_with_raising_plugin(exc: Exception) -> FakeRequest:
    request = FakeRequest(
        {
            "metric": "heart_rate",
            "batch_index": 0,
            "total_batches": 1,
            "samples": [
                {
                    "date": "2026-04-10T12:00:00+00:00",
                    "qty": 72,
                    "source": "Apple Watch Ultra",
                }
            ],
        },
        headers={
            "Idempotency-Key": "batch-failed-001",
            "X-HealthSave-Sync-Run-ID": "run-failed",
            "X-HealthSave-Batch-ID": "batch-failed-001",
            "X-HealthSave-Payload-Hash": "sha256:failed-payload",
            "X-HealthSave-Metric": "heart_rate",
            "X-HealthSave-Batch-Index": "0",
            "X-HealthSave-Total-Batches": "1",
            "X-HealthSave-Sample-Min-Time": "2026-04-10T12:00:00.000Z",
            "X-HealthSave-Sample-Max-Time": "2026-04-10T12:00:00.000Z",
        },
    )
    request.app = type(
        "App",
        (),
        {
            "state": type(
                "State",
                (),
                {"apple_health_plugin": RaisingPlugin(exc)},
            )()
        },
    )()
    return request


def _assert_failed_receipt(session: FakeSession) -> dict:
    receipt = session.insert_params_for("healthsave_sync_receipts")
    assert session.rolled_back is True
    assert receipt is not None
    assert receipt["status"] == "failed"
    return receipt


@pytest.mark.asyncio
async def test_status_endpoint_returns_flat_metric_objects():
    session = FakeSession()
    request = FakeRequest({}, headers={})

    result = await server.apple_status(request, session)

    assert "status" not in result
    assert "counts" not in result
    assert result["heart_rate"] == {"count": 0, "oldest": None, "newest": None}
    assert result["sleep_sessions"] == {"count": 0, "oldest": None, "newest": None}


@pytest.mark.asyncio
async def test_status_is_owner_scoped_to_default_owner():
    """SECURITY-002: status counts are filtered by owner_id so the endpoint can
    no longer report another owner's data. Wire shape unchanged; a single-user
    install (default owner) returns identical numbers."""
    from server.ingestion.owner import DEFAULT_OWNER_ID

    session = FakeSession()
    request = FakeRequest({}, headers={})

    result = await server.apple_status(request, session)

    assert result["heart_rate"] == {"count": 0, "oldest": None, "newest": None}
    scoped = [(sql, p) for sql, p in session.calls if "FROM heart_rate" in sql]
    assert scoped, "expected a heart_rate status query"
    sql, params = scoped[0]
    # The owner scoping clause must be present; migration 025 made the
    # dedicated-table reads filter status='active' first, so it lands as
    # "AND owner_id = ..." rather than opening the WHERE.
    assert "owner_id = :owner_id" in sql
    assert params.get("owner_id") == str(DEFAULT_OWNER_ID)


@pytest.mark.asyncio
async def test_oxygen_saturation_alias_populates_blood_oxygen_table():
    session = FakeSession()
    request = FakeRequest(
        {
            "metric": "oxygen_saturation",
            "samples": [
                {
                    "date": "2026-04-10T12:00:00+00:00",
                    "qty": 0.97,
                    "source": "Apple Watch",
                }
            ],
        }
    )

    result = await server.apple_batch(request, session)

    insert_params = session.insert_params_for("blood_oxygen")
    assert result["records"] == 1
    assert insert_params is not None
    assert insert_params["spo2_pct"] == 97.0
    assert session.insert_params_for("quantity_samples") is None


@pytest.mark.asyncio
async def test_batch_ingest_schedules_anomaly_check_when_on_ingest_enabled():
    session = FakeSession()
    request = FakeRequest(
        {
            "metric": "heart_rate",
            "samples": [
                {
                    "date": "2026-04-10T12:00:00+00:00",
                    "qty": 72,
                    "source": "Apple Watch",
                }
            ],
        }
    )
    request.app = type(
        "App",
        (),
        {
            "state": type(
                "State",
                (),
                {
                    "analysis_config": AnalysisConfig.model_validate(
                        {
                            "analysis": {
                                "anomaly_detection": {
                                    "enabled": True,
                                    "on_ingest": True,
                                }
                            }
                        }
                    ),
                    "analysis_engine": FakeAnalysisEngine(),
                },
            )()
        },
    )()
    background_tasks = FakeBackgroundTasks()

    result = await server.apple_batch(request, session, background_tasks)

    assert result["records"] == 1
    assert len(background_tasks.tasks) == 1
    assert background_tasks.tasks[0][0].__name__ == "run_anomaly_check"


@pytest.mark.asyncio
async def test_apple_batch_invalid_json_returns_400():
    session = FakeSession()
    request = InvalidJsonRequest({"ignored": True})

    with pytest.raises(HTTPException) as exc_info:
        await server.apple_batch(request, session)

    assert exc_info.value.status_code == 400
    assert "json" in exc_info.value.detail.lower()


@pytest.mark.asyncio
async def test_step_count_daily_totals_populate_daily_activity():
    session = FakeSession()
    request = FakeRequest(
        {
            "metric": "step_count",
            "samples": [
                {
                    "date": "2026-04-10T00:00:00+00:00",
                    "qty": 1234,
                    "source": "HealthKit Statistics",
                }
            ],
        }
    )

    result = await server.apple_batch(request, session)

    insert_params = session.insert_params_for("daily_activity")
    assert result["records"] == 1
    assert insert_params is not None
    assert insert_params["steps"] == 1234
    assert session.insert_params_for("quantity_samples") is None


@pytest.mark.asyncio
@pytest.mark.parametrize("metric", ["apple_stand_time", "distance_cycling", "distance_wheelchair"])
async def test_non_summary_daily_metrics_remain_quantity_samples(metric):
    session = FakeSession()
    request = FakeRequest(
        {
            "metric": metric,
            "samples": [
                {
                    "date": "2026-04-10T00:00:00+00:00",
                    "qty": 42,
                    "source": "HealthKit Statistics",
                }
            ],
        }
    )

    result = await server.apple_batch(request, session)

    insert_params = session.insert_params_for("quantity_samples")
    assert result["records"] == 1
    assert insert_params is not None
    assert insert_params["metric_name"] == metric
    assert session.insert_params_for("daily_activity") is None


@pytest.mark.asyncio
async def test_blood_pressure_correlation_preserves_inner_metric_names():
    session = FakeSession()
    request = FakeRequest(
        {
            "metric": "blood_pressure",
            "samples": [
                {
                    "metric": "blood_pressure_systolic",
                    "date": "2026-04-10T09:00:00+00:00",
                    "qty": 120,
                    "source": "Blood Pressure Monitor",
                },
                {
                    "metric": "blood_pressure_diastolic",
                    "date": "2026-04-10T09:00:00+00:00",
                    "qty": 80,
                    "source": "Blood Pressure Monitor",
                },
            ],
        }
    )

    result = await server.apple_batch(request, session)

    inserts = session.all_insert_params_for("quantity_samples")
    assert result["records"] == 2
    assert [row["metric_name"] for row in inserts] == [
        "blood_pressure_systolic",
        "blood_pressure_diastolic",
    ]


@pytest.mark.asyncio
async def test_batch_uses_sample_source_for_device_identity_and_logs_raw_payload():
    session = FakeSession()
    request = FakeRequest(
        {
            "metric": "heart_rate",
            "batch_index": 2,
            "total_batches": 3,
            "samples": [
                {
                    "date": "2026-04-10T12:00:00+00:00",
                    "qty": 72,
                    "source": "Apple Watch Ultra",
                }
            ],
        }
    )

    result = await server.apple_batch(request, session)

    device_lookups = [
        params for sql, params in session.calls if sql.startswith("SELECT id FROM devices")
    ]
    raw_log = session.insert_params_for("raw_ingestion_log")
    assert result["records"] == 1
    assert device_lookups[0]["dt"] == "Apple Watch Ultra"
    assert raw_log is not None
    assert raw_log["source_type"] == "healthsave"
    assert raw_log["endpoint"] == "/api/apple/batch"
    assert json.loads(raw_log["raw_payload"])["metric"] == "heart_rate"


def test_schema_declares_sync_receipts_for_end_to_end_healthsave_proof():
    schema = Path("db/schema.sql").read_text()
    migration = Path("db/migrations/007_healthsave_sync_receipts.sql").read_text()
    additive_migration = Path("db/migrations/011_healthsave_sync_receipt_evidence.sql").read_text()

    for text_blob in (schema, migration):
        assert "healthsave_sync_receipts" in text_blob
        assert "sync_run_id" in text_blob
        assert "batch_id" in text_blob
        assert "idempotency_key" in text_blob
        assert "payload_hash" in text_blob
        assert "records_received" in text_blob
        assert "records_accepted" in text_blob
        assert "records_inserted_new" in text_blob
        assert "records_deduped_existing" in text_blob
        assert "storage_result_level" in text_blob
        assert "sample_min_at" in text_blob
        assert "sample_max_at" in text_blob
        assert "idx_healthsave_sync_receipts_run" in text_blob

    assert "owner_id" in schema
    assert "response_payload" in schema
    assert "uq_healthsave_sync_receipts_owner_batch_id" in schema
    assert "uq_healthsave_sync_receipts_owner_idempotency_key" in schema
    assert "uq_healthsave_sync_receipts_idempotency_key" in migration

    assert "ADD COLUMN IF NOT EXISTS idempotency_key" in additive_migration
    assert "SET idempotency_key = batch_id" in additive_migration
    assert "sync_run_id || ':' || metric" not in additive_migration


def test_public_contract_exposes_specific_sync_run_receipt_route():
    openapi = json.loads(Path("contracts/openapi/v1.locked.json").read_text())
    ts_client = Path("packages/ts/api-client/src/v1.ts").read_text()

    assert "/api/v2/sync/runs/{sync_run_id}" in openapi["paths"]
    assert "/api/v2/sync/runs/{sync_run_id}" in ts_client
    assert "sync_run_api_v2_sync_runs__sync_run_id__get" in ts_client


@pytest.mark.asyncio
async def test_batch_records_healthsave_sync_receipt_headers():
    session = FakeSession()
    request = FakeRequest(
        {
            "metric": "heart_rate",
            "batch_index": 2,
            "total_batches": 3,
            "samples": [
                {
                    "date": "2026-04-10T12:00:00+00:00",
                    "qty": 72,
                    "source": "Apple Watch Ultra",
                }
            ],
        },
        headers={
            "Idempotency-Key": "batch-002",
            "X-HealthSave-Sync-Run-ID": "run-abc",
            "X-HealthSave-Batch-ID": "batch-002",
            "X-HealthSave-Payload-Hash": "sha256:payload",
            "X-HealthSave-Metric": "heart_rate",
            "X-HealthSave-Batch-Index": "2",
            "X-HealthSave-Total-Batches": "3",
            "X-HealthSave-Sync-Mode": "recovery",
            "X-HealthSave-Anchor-Present": "false",
            "X-HealthSave-Lower-Bound-Reason": "local_metric_success",
            "X-HealthSave-Full-Export": "false",
            "X-HealthSave-Query-Lower-Bound": "2026-04-10T11:00:00.000Z",
            "X-HealthSave-Sample-Min-Time": "2026-04-10T12:00:00.000Z",
            "X-HealthSave-Sample-Max-Time": "2026-04-10T12:05:00.000Z",
        },
    )

    result = await server.apple_batch(request, session)

    receipt = session.insert_params_for("healthsave_sync_receipts")
    assert result["records"] == 1
    assert result["verification_level"] == "delivery_receipt"
    assert result["sync_run_id"] == "run-abc"
    assert result["batch_id"] == "batch-002"
    assert result["idempotency_key"] == "batch-002"
    assert result["records_received"] == 1
    assert result["records_accepted"] == 1
    assert result["records_rejected"] == 0
    assert result["records_inserted_new"] is None
    assert result["records_deduped_existing"] is None
    assert result["storage_result_level"] == "accepted_only"
    # BUG-D: header-derived sample_window is now normalized through
    # datetime.isoformat() before being echoed; zero microseconds drop the
    # ``.000`` padding iOS sends. The wire shape stays ISO8601-with-Z and
    # remains parseable by every client that accepted the pre-fix string.
    assert result["sample_window"] == {
        "min_sample_time": "2026-04-10T12:00:00Z",
        "max_sample_time": "2026-04-10T12:05:00Z",
    }
    assert result["per_metric"]["heart_rate"]["received"] == 1
    assert result["per_metric"]["heart_rate"]["accepted"] == 1
    assert receipt is not None
    assert receipt["sync_run_id"] == "run-abc"
    assert receipt["batch_id"] == "batch-002"
    assert receipt["idempotency_key"] == "batch-002"
    assert receipt["owner_id"] == "00000000-0000-0000-0000-000000000001"
    assert receipt["payload_hash"] == "sha256:payload"
    assert receipt["metric"] == "heart_rate"
    assert receipt["batch_index"] == 2
    assert receipt["total_batches"] == 3
    assert receipt["status"] == "processed"
    assert receipt["sync_mode"] == "recovery"
    assert receipt["anchor_present"] is False
    assert receipt["lower_bound_reason"] == "local_metric_success"
    assert receipt["full_export"] is False
    # Timestamps are TIMESTAMPTZ columns, asyncpg refuses raw strings — these
    # arrive from iOS as ISO8601 'Z'-terminated headers and are parsed in
    # record_sync_receipt before binding. The bound value MUST be a
    # datetime.datetime instance with tzinfo, otherwise every quantity-typed
    # batch from iOS HTTP-500s the way the deployed Data Hub did until this fix.
    assert receipt["query_lower_bound_at"] == datetime(2026, 4, 10, 11, 0, 0, tzinfo=UTC)
    assert receipt["records_received"] == 1
    assert receipt["records_accepted"] == 1
    assert receipt["records_inserted_new"] is None
    assert receipt["records_deduped_existing"] is None
    assert receipt["storage_result_level"] == "accepted_only"
    assert receipt["sample_min_at"] == datetime(2026, 4, 10, 12, 0, 0, tzinfo=UTC)
    assert receipt["sample_max_at"] == datetime(2026, 4, 10, 12, 5, 0, tzinfo=UTC)
    assert json.loads(receipt["response_payload"]) == result
    receipt_sql = [sql for sql, _ in session.calls if "INSERT INTO healthsave_sync_receipts" in sql]
    assert any(
        "ON CONFLICT (owner_id, idempotency_key)" in sql
        and "WHERE owner_id IS NOT NULL AND idempotency_key IS NOT NULL" in sql
        for sql in receipt_sql
    )


@pytest.mark.asyncio
async def test_batch_writes_canonical_before_per_metric_projection():
    session = FakeSession()
    request = FakeRequest(
        {
            "metric": "heart_rate",
            "samples": [
                {
                    "date": "2026-04-10T12:00:00+00:00",
                    "qty": 72,
                    "source": "Apple Watch Ultra",
                }
            ],
        }
    )

    result = await server.apple_batch(request, session)

    assert result["records"] == 1
    canonical_index = next(
        index
        for index, (sql, _) in enumerate(session.calls)
        if "INSERT INTO canonical_observations" in sql
    )
    projection_index = next(
        index for index, (sql, _) in enumerate(session.calls) if "INSERT INTO heart_rate" in sql
    )
    assert canonical_index < projection_index


@pytest.mark.asyncio
async def test_batch_receipt_reports_inserted_new_and_existing_row_counts():
    session = StorageBreakdownSession(insert_flags=[True, False])
    request = FakeRequest(
        {
            "metric": "heart_rate",
            "batch_index": 0,
            "total_batches": 1,
            "samples": [
                {"date": "2026-05-28T10:00:00Z", "qty": 72, "source": "Apple Watch"},
                {"date": "2026-05-28T10:01:00Z", "qty": 73, "source": "Apple Watch"},
            ],
        },
        headers={
            "Idempotency-Key": "breakdown-batch",
            "X-HealthSave-Sync-Run-ID": "breakdown-run",
            "X-HealthSave-Batch-ID": "breakdown-batch",
            "X-HealthSave-Payload-Hash": "sha256:breakdown",
            "X-HealthSave-Metric": "heart_rate",
        },
    )

    result = await server.apple_batch(request, session)

    receipt = session.insert_params_for("healthsave_sync_receipts")
    assert result["records_accepted"] == 2
    assert result["records_inserted_new"] == 1
    assert result["records_deduped_existing"] == 1
    assert result["storage_result_level"] == "inserted_vs_existing"
    assert result["per_metric"]["heart_rate"]["inserted_new"] == 1
    assert result["per_metric"]["heart_rate"]["deduped_existing"] == 1
    assert receipt is not None
    assert receipt["records_accepted"] == 2
    assert receipt["records_inserted_new"] == 1
    assert receipt["records_deduped_existing"] == 1
    assert receipt["storage_result_level"] == "inserted_vs_existing"


@pytest.mark.asyncio
async def test_sleep_batch_does_not_report_aggregation_as_rejected():
    """Regression: a healthy full-history sleep sync must NOT report ~95%
    rejected. Stage segments roll up into sessions (preserved in sleep_stages);
    the wire receipt's rejected/skipped reflect only true validation failures,
    and an additive ``records_deduped_in_batch`` field carries legitimate
    duplicate collapse."""
    session = FakeSession()
    request = FakeRequest(
        {
            "metric": "sleep_analysis",
            "batch_index": 0,
            "total_batches": 1,
            "samples": [
                {
                    "startDate": "2026-05-28T23:00:00Z",
                    "endDate": "2026-05-28T23:40:00Z",
                    "value": "core",
                    "source": "Apple Watch",
                },
                {
                    "startDate": "2026-05-28T23:40:00Z",
                    "endDate": "2026-05-29T00:50:00Z",
                    "value": "deep",
                    "source": "Apple Watch",
                },
                {
                    "startDate": "2026-05-29T00:50:00Z",
                    "endDate": "2026-05-29T01:30:00Z",
                    "value": "rem",
                    "source": "Apple Watch",
                },
                {
                    "startDate": "2026-05-29T01:30:00Z",
                    "endDate": "2026-05-29T06:00:00Z",
                    "value": "core",
                    "source": "Apple Watch",
                },
            ],
        },
        headers={"X-HealthSave-Metric": "sleep_analysis"},
    )

    result = await server.apple_batch(request, session)

    assert result["records_received"] == 4
    assert result["records_accepted"] == 1  # four segments -> one session
    assert result["records_rejected"] == 0  # NOT 3 — aggregation is not rejection
    assert result["records_deduped_in_batch"] == 0
    assert result["per_metric"]["sleep_analysis"]["rejected"] == 0
    receipt = session.insert_params_for("healthsave_sync_receipts")
    assert receipt is not None
    assert receipt["records_skipped"] == 0  # the killed lie


@pytest.mark.asyncio
async def test_batch_derives_sample_window_from_start_end_payload_when_headers_absent():
    session = FakeSession()
    request = FakeRequest(
        {
            "metric": "workouts",
            "batch_index": 0,
            "total_batches": 1,
            "samples": [
                {
                    "start": "2026-04-10T06:10:00.000Z",
                    "end": "2026-04-10T06:55:00.000Z",
                    "name": "Running",
                    "duration": 2700,
                    "source": "Apple Watch Ultra",
                },
                {
                    "start": "2026-04-10T07:20:00.000Z",
                    "end": "2026-04-10T08:05:00.000Z",
                    "name": "Cycling",
                    "duration": 2700,
                    "source": "Apple Watch Ultra",
                },
            ],
        },
        headers={
            "Idempotency-Key": "workouts-batch-001",
            "X-HealthSave-Payload-Hash": "sha256:workouts",
        },
    )

    result = await server.apple_batch(request, session)

    receipt = session.insert_params_for("healthsave_sync_receipts")
    assert result["sample_window"] == {
        "min_sample_time": "2026-04-10T06:10:00.000Z",
        "max_sample_time": "2026-04-10T08:05:00.000Z",
    }
    assert receipt is not None
    assert receipt["sample_min_at"] == datetime(2026, 4, 10, 6, 10, 0, tzinfo=UTC)
    assert receipt["sample_max_at"] == datetime(2026, 4, 10, 8, 5, 0, tzinfo=UTC)


@pytest.mark.asyncio
async def test_batch_receipt_converts_iso8601_z_headers_to_datetime():
    """Regression: every quantity-typed batch from iOS HTTP-500'd on the
    deployed Data Hub because asyncpg refuses to encode ISO8601 strings into
    TIMESTAMPTZ columns. The fix parses them in record_sync_receipt; this test
    pins the exact 'Z'-terminated format iOS sends and asserts the bound
    params are timezone-aware datetimes.

    Without this fix, every heart_rate / hrv / blood_oxygen batch from
    HealthSave build 28+ returned HTTP 500 — explaining why heart_rate
    freshness stuck on May 19 in the deployed Data Hub for 8 days.
    """
    session = FakeSession()
    request = FakeRequest(
        {
            "metric": "heart_rate",
            "batch_index": 0,
            "total_batches": 1,
            "samples": [
                {"date": "2026-05-27T10:00:00.000Z", "qty": 72.5, "source": "Apple Watch Ultra"},
            ],
        },
        headers={
            "Idempotency-Key": "audit-key",
            "X-HealthSave-Sync-Run-ID": "audit-run",
            "X-HealthSave-Batch-ID": "audit-batch",
            "X-HealthSave-Payload-Hash": "sha256:audit",
            "X-HealthSave-Metric": "heart_rate",
            "X-HealthSave-Batch-Index": "0",
            "X-HealthSave-Total-Batches": "1",
            "X-HealthSave-Sync-Mode": "latest_changes",
            "X-HealthSave-Anchor-Present": "false",
            "X-HealthSave-Lower-Bound-Reason": "thirty_day_fallback",
            "X-HealthSave-Full-Export": "false",
            # 'Z' suffix — what iOS sends.
            "X-HealthSave-Query-Lower-Bound": "2026-04-27T00:00:00.000Z",
            "X-HealthSave-Sample-Min-Time": "2026-05-27T10:00:00.000Z",
            "X-HealthSave-Sample-Max-Time": "2026-05-27T10:00:00.000Z",
        },
    )

    await server.apple_batch(request, session)

    receipt = session.insert_params_for("healthsave_sync_receipts")
    assert receipt is not None
    for field in ("query_lower_bound_at", "sample_min_at", "sample_max_at"):
        bound = receipt[field]
        assert isinstance(bound, datetime), (
            f"{field} must be a datetime instance, asyncpg refuses raw strings; "
            f"got {type(bound).__name__}"
        )
        assert bound.tzinfo is not None, (
            f"{field} must be timezone-aware so TIMESTAMPTZ binding is unambiguous"
        )
    assert receipt["query_lower_bound_at"] == datetime(2026, 4, 27, 0, 0, 0, tzinfo=UTC)
    assert receipt["sample_min_at"] == datetime(2026, 5, 27, 10, 0, 0, tzinfo=UTC)
    assert receipt["sample_max_at"] == datetime(2026, 5, 27, 10, 0, 0, tzinfo=UTC)


@pytest.mark.asyncio
async def test_batch_receipt_leaves_malformed_timestamp_as_null_instead_of_500():
    """Defensive: if iOS ever sends a malformed timestamp header, the receipt
    binding still must NOT 500. _parse_time_value returns None on parse
    failure; the bound column stays NULL and the batch otherwise succeeds.
    """
    session = FakeSession()
    request = FakeRequest(
        {
            "metric": "heart_rate",
            "batch_index": 0,
            "total_batches": 1,
            "samples": [{"date": "2026-05-27T10:00:00.000Z", "qty": 72, "source": "Apple Watch"}],
        },
        headers={
            "Idempotency-Key": "audit-malformed",
            "X-HealthSave-Sync-Run-ID": "audit-malformed",
            "X-HealthSave-Batch-ID": "audit-malformed",
            "X-HealthSave-Payload-Hash": "sha256:malformed",
            "X-HealthSave-Sample-Min-Time": "not-an-iso8601-string",
            "X-HealthSave-Query-Lower-Bound": "also-garbage",
        },
    )

    result = await server.apple_batch(request, session)

    receipt = session.insert_params_for("healthsave_sync_receipts")
    assert result["records"] == 1
    assert receipt is not None
    assert receipt["query_lower_bound_at"] is None
    assert receipt["sample_min_at"] is None


@pytest.mark.asyncio
async def test_apple_batch_garbage_sample_window_headers_return_null_in_response():
    session = FakeSession()
    request = FakeRequest(
        {
            "metric": "heart_rate",
            "batch_index": 0,
            "total_batches": 1,
            "samples": [],
        },
        headers={
            "X-HealthSave-Sample-Min-Time": "oops-not-iso",
            "X-HealthSave-Sample-Max-Time": "also-bad",
        },
    )

    result = await server.apple_batch(request, session)

    assert result["status"] == "empty"
    assert result["sample_window"]["min_sample_time"] is None
    assert result["sample_window"]["max_sample_time"] is None


@pytest.mark.asyncio
async def test_batch_records_failed_sync_receipt_when_ingest_raises():
    session = FakeSession()
    request = FakeRequest(
        {
            "metric": "heart_rate",
            "batch_index": 0,
            "total_batches": 1,
            "samples": [
                {
                    "date": "2026-04-10T12:00:00+00:00",
                    "qty": 72,
                    "source": "Apple Watch Ultra",
                }
            ],
        },
        headers={
            "Idempotency-Key": "batch-failed-001",
            "X-HealthSave-Sync-Run-ID": "run-failed",
            "X-HealthSave-Batch-ID": "batch-failed-001",
            "X-HealthSave-Payload-Hash": "sha256:failed-payload",
            "X-HealthSave-Metric": "heart_rate",
            "X-HealthSave-Batch-Index": "0",
            "X-HealthSave-Total-Batches": "1",
            "X-HealthSave-Sample-Min-Time": "2026-04-10T12:00:00.000Z",
            "X-HealthSave-Sample-Max-Time": "2026-04-10T12:00:00.000Z",
        },
    )
    request.app = type(
        "App",
        (),
        {
            "state": type(
                "State",
                (),
                {"apple_health_plugin": FailingAppleHealthPlugin()},
            )()
        },
    )()

    # CONTRACT-001: a plugin RuntimeError is deterministic (a retry fails
    # identically), so it is now returned as 422 — NOT a 5xx the frozen iOS
    # client would retry forever. The failed receipt is still recorded and the
    # transaction rolled back before classification.
    with pytest.raises(HTTPException) as exc_info:
        await server.apple_batch(request, session)

    assert exc_info.value.status_code == 422
    assert exc_info.value.detail["error_code"] == "unprocessable_samples"
    assert "forced ingest failure" in exc_info.value.detail["message"]
    receipt = session.insert_params_for("healthsave_sync_receipts")
    assert session.rolled_back is True
    assert receipt is not None
    assert receipt["sync_run_id"] == "run-failed"
    assert receipt["batch_id"] == "batch-failed-001"
    assert receipt["payload_hash"] == "sha256:failed-payload"
    assert receipt["metric"] == "heart_rate"
    assert receipt["batch_index"] == 0
    assert receipt["total_batches"] == 1
    assert receipt["status"] == "failed"
    assert receipt["records_received"] == 1
    assert receipt["records_accepted"] == 0
    assert receipt["sample_min_at"] == datetime(2026, 4, 10, 12, 0, 0, tzinfo=UTC)
    assert receipt["sample_max_at"] == datetime(2026, 4, 10, 12, 0, 0, tzinfo=UTC)
    assert "forced ingest failure" in receipt["error_message"]


@pytest.mark.asyncio
async def test_batch_returns_422_for_overflow_error_and_records_failed_receipt():
    session = FakeSession()
    request = _request_with_raising_plugin(OverflowError("int too large"))

    with pytest.raises(HTTPException) as exc_info:
        await server.apple_batch(request, session)

    receipt = _assert_failed_receipt(session)
    assert exc_info.value.status_code == 422
    assert exc_info.value.detail["status"] == "rejected"
    assert exc_info.value.detail["error_code"] == "unprocessable_samples"
    assert "int too large" in exc_info.value.detail["message"]
    assert receipt["sync_run_id"] == "run-failed"
    assert receipt["batch_id"] == "batch-failed-001"
    assert receipt["records_received"] == 1
    assert receipt["records_accepted"] == 0
    assert "int too large" in receipt["error_message"]


@pytest.mark.asyncio
async def test_batch_returns_422_for_data_error_and_records_failed_receipt():
    session = FakeSession()
    request = _request_with_raising_plugin(
        DataError("INSERT ...", {}, Exception("numeric value out of range"))
    )

    with pytest.raises(HTTPException) as exc_info:
        await server.apple_batch(request, session)

    receipt = _assert_failed_receipt(session)
    assert exc_info.value.status_code == 422
    assert exc_info.value.detail["error_code"] == "unprocessable_samples"
    assert "numeric value out of range" in exc_info.value.detail["message"]
    assert receipt["records_received"] == 1
    assert receipt["records_accepted"] == 0
    assert "numeric value out of range" in receipt["error_message"]


@pytest.mark.asyncio
async def test_batch_returns_422_for_integrity_error_and_records_failed_receipt():
    session = FakeSession()
    request = _request_with_raising_plugin(
        IntegrityError("INSERT ...", {}, Exception("null value in column"))
    )

    with pytest.raises(HTTPException) as exc_info:
        await server.apple_batch(request, session)

    receipt = _assert_failed_receipt(session)
    assert exc_info.value.status_code == 422
    assert exc_info.value.detail["error_code"] == "unprocessable_samples"
    assert "null value in column" in exc_info.value.detail["message"]
    assert receipt["records_received"] == 1
    assert receipt["records_accepted"] == 0
    assert "null value in column" in receipt["error_message"]


@pytest.mark.asyncio
async def test_batch_returns_422_for_value_error_and_records_failed_receipt():
    session = FakeSession()
    request = _request_with_raising_plugin(ValueError("bad date"))

    with pytest.raises(HTTPException) as exc_info:
        await server.apple_batch(request, session)

    receipt = _assert_failed_receipt(session)
    assert exc_info.value.status_code == 422
    assert exc_info.value.detail["error_code"] == "unprocessable_samples"
    assert exc_info.value.detail["message"] == "bad date"
    assert receipt["records_received"] == 1
    assert receipt["records_accepted"] == 0
    assert receipt["error_message"] == "bad date"


@pytest.mark.asyncio
async def test_batch_reraises_operational_error_and_records_failed_receipt():
    session = FakeSession()
    request = _request_with_raising_plugin(
        OperationalError("INSERT ...", {}, Exception("connection reset"))
    )

    with pytest.raises(OperationalError, match="connection reset"):
        await server.apple_batch(request, session)

    receipt = _assert_failed_receipt(session)
    assert receipt["records_received"] == 1
    assert receipt["records_accepted"] == 0
    assert "connection reset" in receipt["error_message"]


@pytest.mark.asyncio
async def test_batch_reraises_interface_error_and_records_failed_receipt():
    session = FakeSession()
    request = _request_with_raising_plugin(
        InterfaceError("INSERT ...", {}, Exception("driver disconnected"))
    )

    with pytest.raises(InterfaceError, match="driver disconnected"):
        await server.apple_batch(request, session)

    receipt = _assert_failed_receipt(session)
    assert receipt["records_received"] == 1
    assert receipt["records_accepted"] == 0
    assert "driver disconnected" in receipt["error_message"]


@pytest.mark.asyncio
async def test_batch_returns_422_for_programming_error_not_500():
    """CONTRACT-001 regression: a ProgrammingError (schema drift, or an ON
    CONFLICT key with no matching unique index) is deterministic and was NOT in
    the old allow-list, so it used to surface as HTTP 500 — which the frozen iOS
    client retries forever, wedging the metric. It must now be a 422 so the
    client retires the poison batch and recovers via Backfill."""
    session = FakeSession()
    request = _request_with_raising_plugin(
        ProgrammingError("INSERT ...", {}, Exception('column "qty" does not exist'))
    )

    with pytest.raises(HTTPException) as exc_info:
        await server.apple_batch(request, session)

    receipt = _assert_failed_receipt(session)
    assert exc_info.value.status_code == 422
    assert exc_info.value.detail["error_code"] == "unprocessable_samples"
    assert "does not exist" in exc_info.value.detail["message"]
    assert receipt["records_accepted"] == 0


@pytest.mark.asyncio
async def test_batch_returns_422_for_unexpected_deterministic_error_not_500():
    """CONTRACT-001 regression: the inverted policy DEFAULTS unknown errors to
    422 (deterministic), not 5xx. A KeyError/TypeError-class bug in the write
    path must not return a 5xx the frozen client would retry forever."""
    session = FakeSession()
    request = _request_with_raising_plugin(KeyError("inserted_new"))

    with pytest.raises(HTTPException) as exc_info:
        await server.apple_batch(request, session)

    _assert_failed_receipt(session)
    assert exc_info.value.status_code == 422
    assert exc_info.value.detail["error_code"] == "unprocessable_samples"


@pytest.mark.asyncio
async def test_batch_reraises_builtin_timeout_error_as_transient():
    """CONTRACT-001: genuinely transient infra errors stay 5xx so the client
    DOES retry. A builtin TimeoutError (== asyncio.TimeoutError) is transient
    and must propagate, not be downgraded to a 422."""
    session = FakeSession()
    request = _request_with_raising_plugin(TimeoutError("statement timeout"))

    with pytest.raises(TimeoutError, match="statement timeout"):
        await server.apple_batch(request, session)

    _assert_failed_receipt(session)


@pytest.mark.asyncio
async def test_batch_reraises_pool_checkout_timeout_as_transient_not_422():
    """CONTRACT-001 gap: SQLAlchemy's connection-POOL checkout timeout is
    ``sqlalchemy.exc.TimeoutError``, which only shares the NAME with the builtin
    TimeoutError (it subclasses SQLAlchemyError, not the builtin). Under load /
    overlapping syncs the pool exhausts and this fires; it is transient infra, so
    it MUST propagate as a 5xx the client retries — never a 422 that the frozen
    iOS/Android clients would park as a permanent ``failedTerminal`` block."""
    session = FakeSession()
    request = _request_with_raising_plugin(
        SQLAlchemyTimeoutError("QueuePool limit of size 5 overflow 10 reached")
    )

    with pytest.raises(SQLAlchemyTimeoutError, match="QueuePool limit"):
        await server.apple_batch(request, session)

    _assert_failed_receipt(session)


@pytest.mark.asyncio
async def test_batch_reraises_disconnection_error_as_transient_not_422():
    """A pool-detected dropped/invalid connection (``DisconnectionError``) is
    transient and not an OperationalError subclass — it must stay 5xx, not 422."""
    session = FakeSession()
    request = _request_with_raising_plugin(DisconnectionError("server closed the connection"))

    with pytest.raises(DisconnectionError, match="server closed the connection"):
        await server.apple_batch(request, session)

    _assert_failed_receipt(session)


def test_connection_invalidated_dbapi_error_classifies_as_transient():
    """A mid-statement disconnect can surface as a DBAPIError subtype that is not
    in the concrete transient set, but SQLAlchemy flags it ``connection_invalidated``.
    The classifier must honor that flag so it stays retryable (5xx), not 422."""
    from server.api.ingest import _is_transient_write_error

    invalidated = ProgrammingError("INSERT ...", {}, Exception("connection lost"))
    invalidated.connection_invalidated = True
    assert _is_transient_write_error(invalidated) is True

    # A genuine deterministic ProgrammingError (not connection-invalidated) stays 422.
    deterministic = ProgrammingError("INSERT ...", {}, Exception('column "qty" does not exist'))
    assert _is_transient_write_error(deterministic) is False


@pytest.mark.asyncio
async def test_batch_records_failed_sync_receipt_when_canonical_write_fails(monkeypatch):
    import server.api.ingest as ingest_module

    monkeypatch.setattr(ingest_module, "_canonical_repo", FailingCanonicalRepository())

    session = FakeSession()
    request = FakeRequest(
        {
            "metric": "heart_rate",
            "batch_index": 0,
            "total_batches": 1,
            "samples": [
                {
                    "date": "2026-04-10T12:00:00+00:00",
                    "qty": 72,
                    "source": "Apple Watch Ultra",
                }
            ],
        },
        headers={
            "Idempotency-Key": "canonical-failed-001",
            "X-HealthSave-Sync-Run-ID": "run-canonical-failed",
            "X-HealthSave-Batch-ID": "canonical-failed-001",
            "X-HealthSave-Payload-Hash": "sha256:canonical-failed-payload",
            "X-HealthSave-Metric": "heart_rate",
        },
    )

    # CONTRACT-001: a canonical-write RuntimeError is deterministic → 422, not a
    # 5xx the frozen iOS client would retry forever. Failed receipt still
    # recorded; the per-metric projection must not have run.
    with pytest.raises(HTTPException) as exc_info:
        await server.apple_batch(request, session)

    assert exc_info.value.status_code == 422
    assert exc_info.value.detail["error_code"] == "unprocessable_samples"
    assert "canonical write failed" in exc_info.value.detail["message"]
    receipt = session.insert_params_for("healthsave_sync_receipts")
    assert session.rolled_back is True
    assert receipt is not None
    assert receipt["status"] == "failed"
    assert receipt["records_accepted"] == 0
    assert "canonical write failed" in receipt["error_message"]
    assert session.insert_params_for("heart_rate") is None


@pytest.mark.asyncio
async def test_batch_rejects_oversized_sample_array_with_422(monkeypatch):
    """SECURITY-004: a batch exceeding MAX_BATCH_SAMPLES is rejected 422
    (batch_too_large) before any write, so an unbounded array cannot exhaust
    memory or hold a DB connection. 422 is frozen-client-safe."""
    import server.api.ingest as ingest_module

    monkeypatch.setattr(ingest_module, "MAX_BATCH_SAMPLES", 2)
    session = FakeSession()
    request = FakeRequest(
        {
            "metric": "heart_rate",
            "batch_index": 0,
            "total_batches": 1,
            "samples": [
                {"date": "2026-04-10T12:00:00+00:00", "qty": 70, "source": "Apple Watch"},
                {"date": "2026-04-10T12:01:00+00:00", "qty": 71, "source": "Apple Watch"},
                {"date": "2026-04-10T12:02:00+00:00", "qty": 72, "source": "Apple Watch"},
            ],
        }
    )

    with pytest.raises(HTTPException) as exc_info:
        await server.apple_batch(request, session)

    assert exc_info.value.status_code == 422
    assert exc_info.value.detail["error_code"] == "batch_too_large"
    # Rejected before any write: no raw log, no commit.
    assert session.insert_params_for("raw_ingestion_log") is None
    assert session.committed is False


@pytest.mark.asyncio
async def test_batch_succeeds_when_receipt_write_fails_after_ingest(monkeypatch, caplog):
    """CONTRACT-002: a sync-receipt write failure must NOT roll back a landed
    ingest or turn it into a 5xx/422. The data is committed first; the receipt is
    best-effort, and its failure is logged (and countered) without affecting the
    response the iOS client receives."""
    import server.api.ingest as ingest_module

    async def _boom(*args, **kwargs):
        raise RuntimeError("receipt insert failed")

    monkeypatch.setattr(ingest_module, "_record_sync_receipt", _boom)

    session = FakeSession()
    request = FakeRequest(
        {
            "metric": "heart_rate",
            "batch_index": 0,
            "total_batches": 1,
            "samples": [{"date": "2026-04-10T12:00:00+00:00", "qty": 72, "source": "Apple Watch"}],
        },
        headers={"X-HealthSave-Metric": "heart_rate"},
    )

    with caplog.at_level("ERROR", logger="healthsave"):
        result = await server.apple_batch(request, session)

    # Ingest succeeded — a delivery-receipt response, not an exception.
    assert result["records"] == 1
    # Data was committed before the receipt failure.
    assert session.committed is True
    assert "sync receipt write failed" in caplog.text.lower()


@pytest.mark.asyncio
async def test_batch_flags_dual_write_divergence_when_canonical_writes_nothing(monkeypatch, caplog):
    """RELIABILITY-001: if the canonical writer lands nothing while the v1
    projection accepts rows (or vice versa), flag it — the consumer-facing table
    may be silently stale while the batch reports success. Telemetry only; the
    ingest still succeeds."""
    import server.api.ingest as ingest_module

    class _ZeroCanonical:
        accepted = 0
        rejected = 0
        observations: list = []

    async def _zero_canonical(*args, **kwargs):
        return _ZeroCanonical()

    monkeypatch.setattr(ingest_module, "_write_canonical_observations", _zero_canonical)

    session = FakeSession()
    request = FakeRequest(
        {
            "metric": "heart_rate",
            "batch_index": 0,
            "total_batches": 1,
            "samples": [{"date": "2026-04-10T12:00:00+00:00", "qty": 72, "source": "Apple Watch"}],
        },
        headers={"X-HealthSave-Metric": "heart_rate"},
    )

    with caplog.at_level("WARNING", logger="healthsave"):
        result = await server.apple_batch(request, session)

    assert result["records"] == 1  # projection accepted; ingest still succeeds
    assert "dual-write divergence" in caplog.text.lower()


@pytest.mark.asyncio
async def test_batch_does_not_flag_divergence_when_both_writers_land_rows(caplog):
    """RELIABILITY-001: a normal batch (both writers land rows) must NOT flag
    divergence — aggregation/dedupe count differences are legitimate, only
    wrote-something vs wrote-nothing is flagged."""
    session = FakeSession()
    request = FakeRequest(
        {
            "metric": "heart_rate",
            "batch_index": 0,
            "total_batches": 1,
            "samples": [{"date": "2026-04-10T12:00:00+00:00", "qty": 72, "source": "Apple Watch"}],
        },
        headers={"X-HealthSave-Metric": "heart_rate"},
    )

    with caplog.at_level("WARNING", logger="healthsave"):
        result = await server.apple_batch(request, session)

    assert result["records"] == 1
    assert "dual-write divergence" not in caplog.text.lower()


class ReceiptIdempotencyConflictSession(FakeSession):
    async def execute(self, statement, params=None):
        sql = " ".join(str(statement).split())
        self.calls.append((sql, params or {}))
        if (
            "INSERT INTO healthsave_sync_receipts" in sql
            and "'processing'" in sql
            and "RETURNING payload_hash" in sql
        ):
            return FakeResult()
        if "FROM healthsave_sync_receipts" in sql:
            assert params == {
                "owner_id": "00000000-0000-0000-0000-000000000001",
                "idempotency_key": "batch-conflict",
            }
            return FakeResult(
                row={
                    "payload_hash": "sha256:first-payload",
                    "status": "processed",
                    "response_payload": {"status": "processed"},
                }
            )
        return await super().execute(statement, params)


class StatefulIdempotencySession(FakeSession):
    """Small stateful DB double for route-level retry ordering.

    It preserves the receipt lookup/write side effect that the behavior under
    test depends on while recording every ingest write. PostgreSQL mechanics are
    covered separately by the storage and E2E suites.
    """

    def __init__(self):
        super().__init__()
        self.receipts: dict[tuple[str, str], dict] = {}
        self.raw_log_id = 0
        self.commit_count = 0

    async def execute(self, statement, params=None):
        sql = " ".join(str(statement).split())
        bound = params or {}
        self.calls.append((sql, bound))

        if (
            "INSERT INTO healthsave_sync_receipts" in sql
            and "'processing'" in sql
            and "RETURNING payload_hash" in sql
        ):
            key = (bound["owner_id"], bound["idempotency_key"])
            existing = self.receipts.get(key)
            reclaimable = existing is None or not existing.get("payload_hash")
            if existing is not None and existing.get("payload_hash") == bound["payload_hash"]:
                reclaimable = existing.get("status") == "failed" or (
                    existing.get("status") in {"processed", "empty"}
                    and not isinstance(existing.get("response_payload"), dict)
                )
            if not reclaimable:
                return FakeResult()
            receipt = {
                **bound,
                "status": "processing",
                "response_payload": None,
            }
            self.receipts[key] = receipt
            return FakeResult(row=dict(receipt))
        if sql.startswith("SELECT") and "FROM healthsave_sync_receipts" in sql:
            key = (bound["owner_id"], bound["idempotency_key"])
            receipt = self.receipts.get(key)
            return FakeResult(row=dict(receipt) if receipt is not None else None)
        if sql.startswith("UPDATE healthsave_sync_receipts") and "status = 'processing'" in sql:
            key = (bound["owner_id"], bound["idempotency_key"])
            receipt = self.receipts.get(key)
            if (
                receipt is None
                or receipt.get("status") != "processing"
                or receipt.get("payload_hash") != bound["payload_hash"]
            ):
                return FakeResult()
            completed = {**receipt, **bound}
            if isinstance(completed.get("response_payload"), str):
                completed["response_payload"] = json.loads(completed["response_payload"])
            self.receipts[key] = completed
            return FakeResult(row=(1,))
        if sql.startswith("SELECT id FROM devices"):
            return FakeResult(row=(1,))
        if sql.startswith("SELECT count(*)"):
            return FakeResult(row=(0, None, None))
        if "INSERT INTO raw_ingestion_log" in sql:
            self.raw_log_id += 1
            return FakeResult(scalar_value=self.raw_log_id)
        if "INSERT INTO healthsave_sync_receipts" in sql:
            key = (bound["owner_id"], bound["idempotency_key"])
            receipt = dict(bound)
            if isinstance(receipt.get("response_payload"), str):
                receipt["response_payload"] = json.loads(receipt["response_payload"])
            existing = self.receipts.get(key)
            same_hash = (
                existing is None
                or not existing.get("payload_hash")
                or (existing.get("payload_hash") == receipt.get("payload_hash"))
            )
            failed_can_update = receipt.get("status") != "failed" or (
                existing is not None and existing.get("status") == "failed"
            )
            if same_hash and failed_can_update:
                self.receipts[key] = receipt
            return FakeResult()
        if sql.startswith(("INSERT INTO quantity_samples", "INSERT INTO daily_activity")):
            return FakeResult(row={"inserted_new": True})
        return FakeResult()

    async def commit(self):
        self.committed = True
        self.commit_count += 1

    def write_calls(self) -> list[tuple[str, dict]]:
        return [
            call
            for call in self.calls
            if call[0].startswith(("INSERT ", "UPDATE ", "DELETE "))
            and not (
                "INSERT INTO healthsave_sync_receipts" in call[0] and "'processing'" in call[0]
            )
        ]


class ConcurrentLookupSession(StatefulIdempotencySession):
    """Model PostgreSQL's unique-index wait across two concurrent requests."""

    def __init__(self):
        super().__init__()
        self.claim_lock = asyncio.Lock()
        self.claim_owner = None

    async def execute(self, statement, params=None):
        sql = " ".join(str(statement).split())
        if (
            "INSERT INTO healthsave_sync_receipts" in sql
            and "'processing'" in sql
            and "RETURNING payload_hash" in sql
        ):
            await self.claim_lock.acquire()
            self.claim_owner = asyncio.current_task()
            result = await super().execute(statement, params)
            if result.first() is None:
                self.claim_owner = None
                self.claim_lock.release()
            return result
        return await super().execute(statement, params)

    async def commit(self):
        await super().commit()
        if self.claim_owner is asyncio.current_task() and self.claim_lock.locked():
            self.claim_owner = None
            self.claim_lock.release()

    async def rollback(self):
        await super().rollback()
        if self.claim_owner is asyncio.current_task() and self.claim_lock.locked():
            self.claim_owner = None
            self.claim_lock.release()


def _daily_total_request(value: float, *, key: str, payload_hash: str) -> FakeRequest:
    return FakeRequest(
        {
            "metric": "distance_walking_running",
            "batch_index": 0,
            "total_batches": 1,
            "samples": [
                {
                    "date": "2026-08-09T04:00:00+00:00",
                    "qty": value,
                    "source": "HealthKit Statistics",
                }
            ],
        },
        headers={
            "Idempotency-Key": key,
            "X-HealthSave-Sync-Run-ID": f"run-{key}",
            "X-HealthSave-Batch-ID": key,
            "X-HealthSave-Payload-Hash": payload_hash,
            "X-HealthSave-Metric": "distance_walking_running",
            "X-HealthSave-Batch-Index": "0",
            "X-HealthSave-Total-Batches": "1",
        },
    )


@pytest.mark.asyncio
async def test_declared_payload_hash_must_match_exact_request_bytes_before_ingest():
    payload = {
        "metric": "distance_walking_running",
        "batch_index": 0,
        "total_batches": 1,
        "samples": [
            {
                "date": "2026-08-09T04:00:00+00:00",
                "qty": 7_100.0,
                "source": "HealthKit Statistics",
            }
        ],
    }
    body = json.dumps(payload, separators=(",", ":")).encode()
    request = BodyAwareFakeRequest(
        payload,
        body,
        headers={
            "Idempotency-Key": "daily-A",
            "X-HealthSave-Payload-Hash": "sha256:" + ("0" * 64),
        },
    )
    session = FakeSession()

    with pytest.raises(HTTPException) as exc_info:
        await server.apple_batch(request, session)

    assert exc_info.value.status_code == 409
    assert exc_info.value.detail["error_code"] == "payload_hash_body_mismatch"
    assert session.insert_params_for("raw_ingestion_log") is None
    assert session.insert_params_for("healthsave_sync_receipts") is None


@pytest.mark.asyncio
async def test_non_ascii_payload_hash_is_rejected_before_ingest_without_a_500():
    payload = {
        "metric": "distance_walking_running",
        "batch_index": 0,
        "total_batches": 1,
        "samples": [],
    }
    body = json.dumps(payload, separators=(",", ":")).encode()
    request = BodyAwareFakeRequest(
        payload,
        body,
        headers={
            "Idempotency-Key": "malformed-hash",
            "X-HealthSave-Payload-Hash": "sha256:\u00e9",
        },
    )
    session = FakeSession()

    with pytest.raises(HTTPException) as exc_info:
        await server.apple_batch(request, session)

    assert exc_info.value.status_code == 409
    assert exc_info.value.detail["error_code"] == "payload_hash_body_mismatch"
    assert session.insert_params_for("raw_ingestion_log") is None
    assert session.insert_params_for("healthsave_sync_receipts") is None


@pytest.mark.asyncio
async def test_idempotency_key_without_optional_hash_replays_using_exact_body_digest():
    payload = {
        "metric": "distance_walking_running",
        "batch_index": 0,
        "total_batches": 1,
        "samples": [
            {
                "date": "2026-08-09T04:00:00+00:00",
                "qty": 7_100.0,
                "source": "HealthKit Statistics",
            }
        ],
    }
    body = json.dumps(payload, separators=(",", ":")).encode()
    request = BodyAwareFakeRequest(
        payload,
        body,
        headers={
            "Idempotency-Key": "daily-key-only",
            "X-HealthSave-Batch-ID": "daily-key-only",
        },
    )
    session = StatefulIdempotencySession()

    first_response = await server.apple_batch(request, session)
    writes_after_first = list(session.write_calls())
    second_response = await server.apple_batch(request, session)

    assert second_response == first_response
    assert session.write_calls() == writes_after_first
    assert session.raw_log_id == 1


@pytest.mark.asyncio
async def test_processed_exact_retry_returns_frozen_response_without_replaying_older_total():
    session = StatefulIdempotencySession()
    first_request = _daily_total_request(7_100.0, key="daily-A", payload_hash="sha256:A")
    corrected_request = _daily_total_request(7_698.1, key="daily-B", payload_hash="sha256:B")

    first_response = await server.apple_batch(first_request, session)
    await server.apple_batch(corrected_request, session)
    writes_after_correction = list(session.write_calls())
    commits_after_correction = session.commit_count

    retry_response = await server.apple_batch(first_request, session)

    assert retry_response == first_response
    assert session.write_calls() == writes_after_correction
    assert session.commit_count == commits_after_correction
    assert session.raw_log_id == 2

    canonical_values = [
        row["numeric_value"]
        for sql, params in session.calls
        if "INSERT INTO canonical_observations" in sql
        for row in (params if isinstance(params, list) else [params])
    ]
    legacy_values = [
        params["distance_m"]
        for sql, params in session.calls
        if sql.startswith("INSERT INTO daily_activity")
    ]
    assert canonical_values == [7_100.0, 7_698.1]
    assert legacy_values == [7_100.0, 7_698.1]


@pytest.mark.asyncio
async def test_exact_retry_does_not_regress_correction_when_original_receipt_write_failed(
    monkeypatch,
):
    import server.api.ingest as ingest_module

    session = StatefulIdempotencySession()
    first_request = _daily_total_request(7_100.0, key="daily-A", payload_hash="sha256:A")
    corrected_request = _daily_total_request(7_698.1, key="daily-B", payload_hash="sha256:B")
    real_record = ingest_module._record_sync_receipt
    failed_once = False

    async def _fail_first_a(*args, **kwargs):
        nonlocal failed_once
        request = kwargs["request"]
        if request.headers["Idempotency-Key"] == "daily-A" and not failed_once:
            failed_once = True
            raise RuntimeError("simulated post-commit receipt failure")
        return await real_record(*args, **kwargs)

    monkeypatch.setattr(ingest_module, "_record_sync_receipt", _fail_first_a)

    first_response = await server.apple_batch(first_request, session)
    await server.apple_batch(corrected_request, session)
    writes_after_correction = list(session.write_calls())
    commits_after_correction = session.commit_count

    retry_response = await server.apple_batch(first_request, session)

    assert retry_response == first_response
    assert session.write_calls() == writes_after_correction
    assert session.commit_count == commits_after_correction
    assert session.raw_log_id == 2


@pytest.mark.asyncio
async def test_concurrent_exact_retries_share_one_ingest_and_one_frozen_response():
    session = ConcurrentLookupSession()
    request = _daily_total_request(7_100.0, key="daily-A", payload_hash="sha256:A")

    first_response, second_response = await asyncio.gather(
        server.apple_batch(request, session),
        server.apple_batch(request, session),
    )

    assert second_response == first_response
    assert session.raw_log_id == 1
    canonical_writes = [
        sql for sql, _ in session.calls if "INSERT INTO canonical_observations" in sql
    ]
    assert len(canonical_writes) == 1


@pytest.mark.asyncio
async def test_concurrent_same_key_with_different_hash_rejects_loser_before_ingest():
    session = ConcurrentLookupSession()
    first_request = _daily_total_request(7_100.0, key="shared", payload_hash="sha256:A")
    second_request = _daily_total_request(7_698.1, key="shared", payload_hash="sha256:B")

    results = await asyncio.gather(
        server.apple_batch(first_request, session),
        server.apple_batch(second_request, session),
        return_exceptions=True,
    )

    successes = [result for result in results if isinstance(result, dict)]
    conflicts = [result for result in results if isinstance(result, HTTPException)]
    assert len(successes) == 1
    assert len(conflicts) == 1
    assert conflicts[0].status_code == 409
    assert conflicts[0].detail["error_code"] == "idempotency_key_payload_mismatch"
    assert session.raw_log_id == 1


@pytest.mark.asyncio
async def test_failed_exact_receipt_remains_retryable():
    session = StatefulIdempotencySession()
    request = _daily_total_request(7_100.0, key="daily-failed", payload_hash="sha256:failed")
    session.receipts[("00000000-0000-0000-0000-000000000001", "daily-failed")] = {
        "idempotency_key": "daily-failed",
        "payload_hash": "sha256:failed",
        "status": "failed",
        "response_payload": None,
    }

    response = await server.apple_batch(request, session)

    assert response["status"] == "processed"
    assert session.raw_log_id == 1
    assert any("INSERT INTO canonical_observations" in sql for sql, _ in session.calls)
    assert any(sql.startswith("INSERT INTO daily_activity") for sql, _ in session.calls)


@pytest.mark.asyncio
async def test_legacy_receipt_without_owner_remains_non_replayable():
    session = StatefulIdempotencySession()
    request = _daily_total_request(7_100.0, key="legacy-key", payload_hash="sha256:legacy")
    session.receipts[(None, "legacy-key")] = {
        "idempotency_key": "legacy-key",
        "payload_hash": "sha256:legacy",
        "status": "processed",
        "response_payload": {"status": "processed", "records": 999},
    }

    response = await server.apple_batch(request, session)

    assert response["records"] == 1
    assert session.raw_log_id == 1
    assert any("INSERT INTO canonical_observations" in sql for sql, _ in session.calls)


@pytest.mark.asyncio
async def test_processed_receipt_without_stored_hash_remains_non_replayable():
    owner = "00000000-0000-0000-0000-000000000001"
    session = StatefulIdempotencySession()
    request = _daily_total_request(7_100.0, key="hashless-key", payload_hash="sha256:current")
    session.receipts[(owner, "hashless-key")] = {
        "idempotency_key": "hashless-key",
        "payload_hash": None,
        "status": "processed",
        "response_payload": {"status": "processed", "records": 999},
    }

    response = await server.apple_batch(request, session)

    assert response["records"] == 1
    assert session.raw_log_id == 1
    assert any("INSERT INTO canonical_observations" in sql for sql, _ in session.calls)


@pytest.mark.asyncio
async def test_processed_receipt_from_another_owner_cannot_suppress_ingest(monkeypatch):
    import server.api.ingest as ingest_module

    first_owner = "00000000-0000-0000-0000-000000000001"
    second_owner = "00000000-0000-0000-0000-000000000002"
    session = StatefulIdempotencySession()
    session.receipts[(first_owner, "shared-key")] = {
        "idempotency_key": "shared-key",
        "payload_hash": "sha256:same-bytes",
        "status": "processed",
        "response_payload": {"status": "processed", "records": 999},
    }
    monkeypatch.setattr(
        ingest_module,
        "resolve_owner_id",
        lambda raw: UUID(raw) if raw else UUID(first_owner),
    )
    request = _daily_total_request(7_100.0, key="shared-key", payload_hash="sha256:same-bytes")
    request.headers["x-user-id"] = second_owner

    response = await server.apple_batch(request, session)

    assert response["records"] == 1
    assert response["records"] != 999
    assert session.raw_log_id == 1
    assert any("INSERT INTO canonical_observations" in sql for sql, _ in session.calls)


@pytest.mark.asyncio
async def test_batch_rejects_same_idempotency_key_with_different_payload_hash_before_ingest():
    session = ReceiptIdempotencyConflictSession()
    request = FakeRequest(
        {
            "metric": "heart_rate",
            "batch_index": 0,
            "total_batches": 1,
            "samples": [
                {
                    "date": "2026-04-10T12:00:00+00:00",
                    "qty": 72,
                    "source": "Apple Watch Ultra",
                }
            ],
        },
        headers={
            "Idempotency-Key": "batch-conflict",
            "X-HealthSave-Payload-Hash": "sha256:second-payload",
        },
    )

    with pytest.raises(HTTPException) as exc_info:
        await server.apple_batch(request, session)

    assert exc_info.value.status_code == 409
    assert exc_info.value.detail["error_code"] == "idempotency_key_payload_mismatch"
    assert session.insert_params_for("raw_ingestion_log") is None
    assert session.insert_params_for("healthsave_sync_receipts") is None


@pytest.mark.asyncio
async def test_setup_diagnostics_identifies_datahub_without_grafana_dependency():
    from server.api.sync import setup_diagnostics

    result = await setup_diagnostics()

    assert result["service"] == "health-data-hub"
    assert result["kind"] == "HealthSave Data Hub API"
    assert result["health_endpoint"] == "/api/health"
    assert result["latest_sync_endpoint"] == "/api/v2/sync/runs/latest"
    assert result["anomalies_endpoint"] == "/api/v2/sync/anomalies"
    assert result["packed_readings"] is True
    assert result["grafana_required"] is False
    assert "Grafana" in result["wrong_port_hint"]


@pytest.mark.asyncio
@pytest.mark.parametrize("audit_log", [object(), None], ids=["upload log", "no upload log"])
async def test_setup_diagnostics_takes_single_readings_only_with_an_upload_log(audit_log):
    from server.api.sync import setup_diagnostics

    state = SimpleNamespace(audit_log=audit_log)
    result = await setup_diagnostics(SimpleNamespace(app=SimpleNamespace(state=state)))

    assert result["packed_readings"] is (audit_log is not None)


class OverlappingSyncRunsSession(FakeSession):
    async def execute(self, statement, params=None):
        sql = " ".join(str(statement).split())
        self.calls.append((sql, params or {}))
        if "count(DISTINCT sync_run_id)" in sql and "healthsave_sync_receipts" in sql:
            return FakeResult(
                rows=[
                    {
                        "metric": "heart_rate",
                        "sync_runs": 9,
                        "batches_seen": 348,
                        "records_accepted": 682478,
                        "first_seen_at": "2026-05-15T16:44:53Z",
                        "latest_seen_at": "2026-05-15T16:51:34Z",
                    }
                ]
            )
        return await super().execute(statement, params)


@pytest.mark.asyncio
async def test_sync_anomalies_detects_overlapping_metric_runs_before_users_guess():
    from storage.timescale import sync_receipts

    session = OverlappingSyncRunsSession()

    result = await sync_receipts.sync_anomalies(session)

    assert result["status"] == "warning"
    assert result["summary"]["overlapping_metrics"] == 1
    assert result["summary"]["max_concurrent_sync_runs"] == 9
    anomaly = result["anomalies"][0]
    assert anomaly["type"] == "overlapping_sync_runs"
    assert anomaly["severity"] == "critical"
    assert anomaly["metric"] == "heart_rate"
    assert anomaly["sync_runs"] == 9
    assert "Force quit" in anomaly["recommended_action"]


@pytest.mark.asyncio
async def test_sync_anomalies_returns_ok_when_no_overlaps_are_seen():
    from storage.timescale import sync_receipts

    session = FakeSession()

    result = await sync_receipts.sync_anomalies(session)

    assert result["status"] == "ok"
    assert result["summary"]["overlapping_metrics"] == 0
    assert result["anomalies"] == []


class SpecificSyncRunSession(FakeSession):
    async def execute(self, statement, params=None):
        sql = " ".join(str(statement).split())
        self.calls.append((sql, params or {}))
        if (
            "FROM healthsave_sync_receipts" in sql
            and "WHERE sync_run_id = :sync_run_id" in sql
            and "GROUP BY metric" in sql
        ):
            assert params == {"sync_run_id": "run-abc"}
            return FakeResult(
                rows=[
                    {
                        "metric": "heart_rate",
                        "batches_seen": 2,
                        "batches_processed": 2,
                        "batches_empty": 0,
                        "batches_failed": 0,
                        "records_accepted": 512,
                        "records_inserted_new": 112,
                        "records_deduped_existing": 400,
                        "storage_result_level": "inserted_vs_existing",
                        "records_skipped": 0,
                        "records_received": 512,
                        "sample_min_at": "2026-05-23T10:00:00Z",
                        "sample_max_at": "2026-05-23T10:02:00Z",
                        "latest_sample_at": "2026-05-23T10:02:00Z",
                        "started_at": "2026-05-23T10:01:00Z",
                        "completed_at": "2026-05-23T10:02:00Z",
                    },
                    {
                        "metric": "steps",
                        "batches_seen": 1,
                        "batches_processed": 1,
                        "batches_empty": 0,
                        "batches_failed": 0,
                        "records_accepted": 24,
                        "records_inserted_new": 24,
                        "records_deduped_existing": 0,
                        "storage_result_level": "inserted_vs_existing",
                        "records_skipped": 0,
                        "records_received": 24,
                        "sample_min_at": "2026-05-23T10:00:00Z",
                        "sample_max_at": "2026-05-23T10:03:00Z",
                        "latest_sample_at": "2026-05-23T10:03:00Z",
                        "started_at": "2026-05-23T10:03:00Z",
                        "completed_at": "2026-05-23T10:03:05Z",
                    },
                ]
            )
        return await super().execute(statement, params)


class LatestSyncRunSession(FakeSession):
    async def execute(self, statement, params=None):
        sql = " ".join(str(statement).split())
        self.calls.append((sql, params or {}))
        if "SELECT sync_run_id FROM healthsave_sync_receipts" in sql:
            return FakeResult(row={"sync_run_id": "run-latest"})
        if "GROUP BY sync_run_id" in sql:
            return FakeResult(
                row={
                    "sync_run_id": "run-latest",
                    "started_at": "2026-05-24T07:10:00Z",
                    "completed_at": "2026-05-24T07:13:22Z",
                    "batches_seen": 2,
                    "batches_processed": 2,
                    "batches_empty": 0,
                    "batches_failed": 0,
                    "records_received": 512,
                    "records_accepted": 488,
                    "records_inserted_new": 88,
                    "records_deduped_existing": 400,
                    "storage_result_level": "inserted_vs_existing",
                    "records_skipped": 24,
                    "sample_min_at": "2026-05-24T07:10:00Z",
                    "sample_max_at": "2026-05-24T07:13:00Z",
                    "metrics": ["heart_rate"],
                }
            )
        return await super().execute(statement, params)


@pytest.mark.asyncio
async def test_latest_sync_run_exposes_sample_window_separately_from_receipt_time():
    from storage.timescale import sync_receipts

    session = LatestSyncRunSession()

    result = await sync_receipts.latest_sync_run(session)

    assert result["status"] == "ok"
    assert result["sync_run_id"] == "run-latest"
    assert result["completed_at"] == "2026-05-24T07:13:22Z"
    assert result["sample_window"]["max_sample_time"] == "2026-05-24T07:13:00Z"
    assert result["latest_sample_time"] == "2026-05-24T07:13:00Z"
    assert result["records_inserted_new"] == 88
    assert result["records_deduped_existing"] == 400
    assert result["storage_result_level"] == "inserted_vs_existing"


@pytest.mark.asyncio
async def test_sync_run_summary_reports_delivery_receipt_level_for_one_run():
    from storage.timescale import sync_receipts

    session = SpecificSyncRunSession()

    result = await sync_receipts.sync_run(session, "run-abc")

    assert result["status"] == "ok"
    assert result["sync_run_id"] == "run-abc"
    assert result["verification_level"] == "delivery_receipt"
    assert result["summary"]["batches_seen"] == 3
    assert result["summary"]["records_received"] == 536
    assert result["summary"]["records_accepted"] == 536
    assert result["summary"]["records_inserted_new"] == 136
    assert result["summary"]["records_deduped_existing"] == 400
    assert result["summary"]["storage_result_level"] == "inserted_vs_existing"
    assert result["per_metric"]["heart_rate"]["accepted"] == 512
    assert result["per_metric"]["heart_rate"]["inserted_new"] == 112
    assert result["per_metric"]["heart_rate"]["deduped_existing"] == 400
    assert (
        result["per_metric"]["heart_rate"]["sample_window"]["max_sample_time"]
        == "2026-05-23T10:02:00Z"
    )
    assert result["per_metric"]["heart_rate"]["latest_sample_time"] == "2026-05-23T10:02:00Z"
    assert result["per_metric"]["steps"]["batches_seen"] == 1


class SyncCoverageSession(FakeSession):
    async def execute(self, statement, params=None):
        sql = " ".join(str(statement).split())
        self.calls.append((sql, params or {}))
        if "WITH receipt_coverage AS" in sql and "destination_coverage AS" in sql:
            return FakeResult(
                rows=[
                    {
                        "metric": "heart_rate",
                        "batches_seen": 20,
                        "batches_processed": 20,
                        "batches_empty": 0,
                        "batches_failed": 0,
                        "records_received": 40000,
                        "records_accepted": 40000,
                        "records_skipped": 0,
                        "newest_receipt_at": "2026-05-26T00:06:12Z",
                        "receipt_sample_min_at": "2025-02-21T21:00:00Z",
                        "receipt_sample_max_at": "2025-03-04T20:59:00Z",
                        "destination_row_count": 864909,
                        "latest_destination_sample_at": "2026-05-19T16:59:47.667Z",
                    }
                ]
            )
        return await super().execute(statement, params)


@pytest.mark.asyncio
async def test_sync_coverage_separates_receipt_time_from_destination_sample_freshness():
    from storage.timescale import sync_receipts

    session = SyncCoverageSession()

    result = await sync_receipts.sync_coverage(session)

    assert result["status"] == "ok"
    assert result["summary"]["metrics_seen"] == 1
    metric = result["metrics"][0]
    assert metric["metric"] == "heart_rate"
    assert metric["newest_receipt_at"] == "2026-05-26T00:06:12Z"
    assert metric["receipt_sample_window"]["max_sample_time"] == "2025-03-04T20:59:00Z"
    assert metric["latest_destination_sample_time"] == "2026-05-19T16:59:47.667Z"
    assert metric["freshness_state"] == "stale_payload"


class SyncCoverageGH14Session(FakeSession):
    """Coverage rows shaped like the post-GH#14 query for metrics that used to
    perpetually resend: daily_activity rollups (destination stored at midnight,
    plus the day-grain ``adjusted_latest_destination_sample_at``), a dedicated
    table (body_temperature), and a rollup the client sent but that was never
    stored (no destination row -> adjusted stays NULL).
    """

    async def execute(self, statement, params=None):
        sql = " ".join(str(statement).split())
        self.calls.append((sql, params or {}))
        if "WITH receipt_coverage AS" in sql and "destination_coverage AS" in sql:
            return FakeResult(
                rows=[
                    # Rollup metric: destination row exists at midnight, client
                    # uploaded a within-day sample. Adjusted = GREATEST(midnight,
                    # receipt) = the within-day receipt time.
                    {
                        "metric": "step_count",
                        "batches_seen": 5,
                        "batches_processed": 5,
                        "batches_empty": 0,
                        "batches_failed": 0,
                        "records_received": 500,
                        "records_accepted": 500,
                        "records_skipped": 0,
                        "newest_receipt_at": "2026-06-15T18:00:00Z",
                        "receipt_sample_min_at": "2026-06-15T00:01:00Z",
                        "receipt_sample_max_at": "2026-06-15T17:38:00Z",
                        "destination_row_count": 1,
                        "latest_destination_sample_at": "2026-06-15T00:00:00Z",
                        "adjusted_latest_destination_sample_at": "2026-06-15T17:38:00Z",
                    },
                    # Dedicated table with real per-sample timestamps: no
                    # adjustment, destination already >= receipt.
                    {
                        "metric": "body_temperature",
                        "batches_seen": 2,
                        "batches_processed": 2,
                        "batches_empty": 0,
                        "batches_failed": 0,
                        "records_received": 4,
                        "records_accepted": 4,
                        "records_skipped": 0,
                        "newest_receipt_at": "2026-06-15T08:00:00Z",
                        "receipt_sample_min_at": "2026-06-14T22:00:00Z",
                        "receipt_sample_max_at": "2026-06-15T07:30:00Z",
                        "destination_row_count": 4,
                        "latest_destination_sample_at": "2026-06-15T07:30:00Z",
                        "adjusted_latest_destination_sample_at": "2026-06-15T07:30:00Z",
                    },
                    # Rollup metric the client sent but that was never stored:
                    # no destination row, so the NOT-NULL guard keeps adjusted
                    # NULL and the client correctly keeps retrying.
                    {
                        "metric": "flights_climbed",
                        "batches_seen": 1,
                        "batches_processed": 1,
                        "batches_empty": 0,
                        "batches_failed": 0,
                        "records_received": 10,
                        "records_accepted": 10,
                        "records_skipped": 0,
                        "newest_receipt_at": "2026-06-15T18:00:00Z",
                        "receipt_sample_min_at": "2026-06-15T09:00:00Z",
                        "receipt_sample_max_at": "2026-06-15T16:00:00Z",
                        "destination_row_count": 0,
                        "latest_destination_sample_at": None,
                        "adjusted_latest_destination_sample_at": None,
                    },
                ]
            )
        return await super().execute(statement, params)


@pytest.mark.asyncio
async def test_sync_coverage_day_rollup_metric_reports_fresh_via_adjusted_timestamp():
    """GH#14: a daily_activity rollup whose destination is stored at midnight
    must report ``latest_destination_sample_time`` >= the client's within-day
    sample (the field iOS reads) so the client stops resending."""
    from storage.timescale import sync_receipts

    result = await sync_receipts.sync_coverage(SyncCoverageGH14Session())
    by_metric = {row["metric"]: row for row in result["metrics"]}

    step = by_metric["step_count"]
    # The reported destination sample is the adjusted (day-grain) value, NOT the
    # raw midnight timestamp — otherwise the client sees destination < its upload.
    assert step["latest_destination_sample_time"] == "2026-06-15T17:38:00Z"
    assert step["freshness_state"] == "fresh"
    assert step["destination_row_count"] == 1


@pytest.mark.asyncio
async def test_sync_coverage_dedicated_table_metric_is_fresh_without_adjustment():
    """body_temperature stores real per-sample timestamps; once it has a
    destination entry it reports fresh (the missing-entry bug is gone)."""
    from storage.timescale import sync_receipts

    result = await sync_receipts.sync_coverage(SyncCoverageGH14Session())
    body = {row["metric"]: row for row in result["metrics"]}["body_temperature"]

    assert body["destination_row_count"] == 4
    assert body["latest_destination_sample_time"] == "2026-06-15T07:30:00Z"
    assert body["freshness_state"] == "fresh"


@pytest.mark.asyncio
async def test_sync_coverage_unstored_rollup_metric_stays_receipt_only():
    """The GREATEST() guard must NOT mask genuinely-unwritten data: a rollup
    metric with no destination row reports receipt_only so the client keeps
    retrying (resending is correct when the data really is missing)."""
    from storage.timescale import sync_receipts

    result = await sync_receipts.sync_coverage(SyncCoverageGH14Session())
    flights = {row["metric"]: row for row in result["metrics"]}["flights_climbed"]

    assert flights["destination_row_count"] == 0
    assert flights["latest_destination_sample_time"] is None
    assert flights["freshness_state"] == "receipt_only"


def test_sync_coverage_union_mirrors_ingest_routing():
    """GH#14 drift guard: every metric the ingest path routes to a destination
    other than the quantity_samples catch-all keyed by its own name MUST appear
    in destination_union, or its receipts never match a destination row and the
    frozen client resends forever. Derived from the routing source of truth so a
    future dedicated/daily destination added without a coverage entry fails here
    instead of silently shipping a resend loop."""
    from normalization.mappers import DAILY_ACTIVITY_QUANTITY_FIELDS, DEDICATED_TABLES
    from storage.timescale import sync_receipts

    union_sql = sync_receipts._destination_union_sql()

    # Dedicated tables: check the destination TABLE is queried (multiple metric
    # names can alias one table, e.g. blood_oxygen/oxygen_saturation).
    for metric, spec in DEDICATED_TABLES.items():
        assert f"FROM {spec['table']}" in union_sql, (
            f"dedicated {metric!r} -> table {spec['table']!r} not in destination_union"
        )

    # daily_activity rollups: each wire metric + its column filter must be present.
    for metric, (column, _converter) in DAILY_ACTIVITY_QUANTITY_FIELDS.items():
        assert f"'{metric}'" in union_sql, f"daily rollup {metric!r} missing from destination_union"
        assert f"WHERE {column} IS NOT NULL" in union_sql, (
            f"daily rollup {metric!r} not filtered on its column {column!r}"
        )

    # Special-case routes handled outside the catch-all (and ECG's divergent name).
    for metric in (
        "activity_summaries",
        "sleep_analysis",
        "workouts",
        "ecg",
        "medication_dose_event",
    ):
        assert f"'{metric}'" in union_sql, (
            f"special-case metric {metric!r} missing from destination_union"
        )


def test_sync_coverage_gh14_looping_metrics_all_have_destination_entries():
    """Explicit regression pin for the 10 iOS-emitted metrics that looped (the
    original issue listed only 6 — this also covers active_energy_burned,
    apple_exercise_time, ecg, and medication_dose_event)."""
    from storage.timescale import sync_receipts

    union_sql = sync_receipts._destination_union_sql()
    looping = (
        "step_count",
        "distance_walking_running",
        "flights_climbed",
        "active_energy_burned",
        "basal_energy_burned",
        "apple_exercise_time",
        "body_temperature",
        "wrist_temperature",
        "ecg",
        "medication_dose_event",
    )
    missing = sorted(m for m in looping if f"'{m}'" not in union_sql)
    assert missing == [], f"destination_union still missing GH#14 metrics: {missing}"

    # The date-rollup adjustment must apply to exactly the daily_activity-keyed
    # metrics (so within-day uploads are not falsely flagged stale).
    assert "activity_summaries" in sync_receipts.DATE_ROLLUP_METRICS
    assert "step_count" in sync_receipts.DATE_ROLLUP_METRICS
    # Dedicated-table metrics store real timestamps and must NOT be adjusted.
    assert "body_temperature" not in sync_receipts.DATE_ROLLUP_METRICS


@pytest.mark.asyncio
async def test_sleep_stage_batches_upsert_sessions_and_write_stage_rows():
    session = FakeSession()
    request = FakeRequest(
        {
            "metric": "sleep_analysis",
            "samples": [
                {
                    "date": "2026-04-10T22:00:00+00:00",
                    "endDate": "2026-04-10T23:00:00+00:00",
                    "value": "core",
                    "source": "Apple Watch",
                },
                {
                    "date": "2026-04-10T23:00:00+00:00",
                    "endDate": "2026-04-11T00:00:00+00:00",
                    "value": "deep",
                    "source": "Apple Watch",
                },
            ],
        }
    )

    result = await server.apple_batch(request, session)

    sleep_session_sql = [sql for sql, _ in session.calls if "INSERT INTO sleep_sessions" in sql]
    sleep_stage_rows = session.all_insert_params_for("sleep_stages")
    assert result["records"] == 1
    assert any("ON CONFLICT" in sql for sql in sleep_session_sql)
    assert len(sleep_stage_rows) == 2
    assert {row["stage"] for row in sleep_stage_rows} == {"core", "deep"}


@pytest.mark.asyncio
async def test_workouts_are_upserted_by_device_and_start_time():
    session = FakeSession()
    request = FakeRequest(
        {
            "metric": "workouts",
            "samples": [
                {
                    "name": "Running",
                    "start": "2026-04-10T07:00:00+00:00",
                    "end": "2026-04-10T07:45:00+00:00",
                    "duration": 2700,
                    "source": "Apple Watch",
                }
            ],
        }
    )

    result = await server.apple_batch(request, session)

    workout_sql = [sql for sql, _ in session.calls if "INSERT INTO workouts" in sql]
    assert result["records"] == 1
    assert any("ON CONFLICT" in sql for sql in workout_sql)


@pytest.mark.asyncio
async def test_invalid_quantity_values_are_skipped_without_failing_batch():
    session = FakeSession()
    request = FakeRequest(
        {
            "metric": "respiratory_rate",
            "samples": [
                {
                    "date": "2026-04-10T12:00:00+00:00",
                    "qty": "not-a-number",
                    "source": "Apple Watch",
                }
            ],
        }
    )

    result = await server.apple_batch(request, session)

    assert result["records"] == 0
    assert session.insert_params_for("quantity_samples") is None
    assert session.committed is True


@pytest.mark.asyncio
async def test_status_logs_database_query_failures(caplog):
    session = FailingStatusSession()
    request = FakeRequest({}, headers={})

    with caplog.at_level("WARNING", logger="healthsave"):
        result = await server.apple_status(request, session)

    assert result["heart_rate"] == {"count": 0, "oldest": None, "newest": None}
    assert "Status query failed for heart_rate" in caplog.text


def test_api_spec_documents_full_healthsave_metric_catalog():
    api_doc = Path("API.md").read_text()
    expected_metrics = [
        "heart_rate",
        "resting_heart_rate",
        "walking_heart_rate_average",
        "heart_rate_variability",
        "heart_rate_recovery",
        "atrial_fibrillation_burden",
        "vo2_max",
        "oxygen_saturation",
        "respiratory_rate",
        "peripheral_perfusion_index",
        "blood_pressure_systolic",
        "blood_pressure_diastolic",
        "blood_glucose",
        "insulin_delivery",
        "blood_alcohol_content",
        "number_of_alcoholic_beverages",
        "step_count",
        "distance_walking_running",
        "distance_cycling",
        "distance_swimming",
        "distance_wheelchair",
        "distance_downhill_snow_sports",
        "distance_cross_country_skiing",
        "distance_paddle_sports",
        "distance_rowing",
        "distance_skating_sports",
        "flights_climbed",
        "swimming_stroke_count",
        "push_count",
        "nike_fuel",
        "apple_exercise_time",
        "apple_stand_time",
        "apple_move_time",
        "active_energy_burned",
        "basal_energy_burned",
        "number_of_times_fallen",
        "walking_speed",
        "walking_step_length",
        "walking_asymmetry",
        "walking_double_support",
        "stair_ascent_speed",
        "stair_descent_speed",
        "apple_walking_steadiness",
        "six_minute_walk_test_distance",
        "running_power",
        "running_speed",
        "running_stride_length",
        "running_vertical_oscillation",
        "running_ground_contact_time",
        "cycling_speed",
        "cycling_power",
        "cycling_cadence",
        "cycling_functional_threshold_power",
        "cross_country_skiing_speed",
        "paddle_sports_speed",
        "rowing_speed",
        "physical_effort",
        "workout_effort_score",
        "estimated_workout_effort_score",
        "body_temperature",
        "wrist_temperature",
        "basal_body_temperature",
        "body_mass",
        "body_fat_percentage",
        "bmi",
        "lean_body_mass",
        "height",
        "waist_circumference",
        "electrodermal_activity",
        "forced_expiratory_volume_1",
        "forced_vital_capacity",
        "peak_expiratory_flow_rate",
        "inhaler_usage",
        "sleeping_breathing_disturbances",
        "environmental_audio_exposure",
        "headphone_audio_exposure",
        "environmental_sound_reduction",
        "uv_exposure",
        "time_in_daylight",
        "underwater_depth",
        "water_temperature",
        "dietary_energy_consumed",
        "dietary_protein",
        "dietary_fat_total",
        "dietary_fat_saturated",
        "dietary_fat_monounsaturated",
        "dietary_fat_polyunsaturated",
        "dietary_carbohydrates",
        "dietary_sugar",
        "dietary_fiber",
        "dietary_cholesterol",
        "dietary_sodium",
        "dietary_potassium",
        "dietary_calcium",
        "dietary_iron",
        "dietary_magnesium",
        "dietary_phosphorus",
        "dietary_zinc",
        "dietary_manganese",
        "dietary_copper",
        "dietary_selenium",
        "dietary_chromium",
        "dietary_molybdenum",
        "dietary_chloride",
        "dietary_biotin",
        "dietary_vitamin_a",
        "dietary_vitamin_b6",
        "dietary_vitamin_b12",
        "dietary_vitamin_c",
        "dietary_vitamin_d",
        "dietary_vitamin_e",
        "dietary_vitamin_k",
        "dietary_folate",
        "dietary_niacin",
        "dietary_pantothenic_acid",
        "dietary_riboflavin",
        "dietary_thiamin",
        "dietary_iodine",
        "dietary_water",
        "dietary_caffeine",
        "sleep_analysis",
        "workouts",
        "activity_summaries",
        "ecg",
        "blood_pressure",
        "high_heart_rate_event",
        "low_heart_rate_event",
        "irregular_heart_rhythm_event",
        "low_cardio_fitness_event",
        "mindful_session",
        "handwashing_event",
        "toothbrushing_event",
        "environmental_audio_exposure_event",
        "headphone_audio_exposure_event",
        "apple_walking_steadiness_event",
        "menstrual_flow",
        "intermenstrual_bleeding",
        "ovulation_test_result",
        "cervical_mucus_quality",
        "sexual_activity",
        "contraceptive",
        "pregnancy",
        "pregnancy_test_result",
        "lactation",
        "progesterone_test_result",
        "infrequent_menstrual_cycles",
        "irregular_menstrual_cycles",
        "persistent_intermenstrual_bleeding",
        "prolonged_menstrual_periods",
        "bleeding_after_pregnancy",
        "bleeding_during_pregnancy",
        "abdominal_cramps",
        "acne",
        "appetite_changes",
        "generalized_body_ache",
        "bloating",
        "breast_pain",
        "chest_tightness_or_pain",
        "chills",
        "constipation",
        "coughing",
        "diarrhea",
        "dizziness",
        "fainting",
        "fatigue",
        "fever",
        "headache",
        "heartburn",
        "hot_flashes",
        "lower_back_pain",
        "loss_of_smell",
        "loss_of_taste",
        "mood_changes",
        "nausea",
        "pelvic_pain",
        "rapid_pounding_or_fluttering_heartbeat",
        "runny_nose",
        "shortness_of_breath",
        "sinus_congestion",
        "skipped_heartbeat",
        "sleep_changes",
        "sore_throat",
        "vomiting",
        "wheezing",
        "bladder_incontinence",
        "dry_skin",
        "hair_loss",
        "vaginal_dryness",
        "memory_lapse",
        "night_sweats",
        "sleep_apnea_event",
    ]

    missing = [metric for metric in expected_metrics if f"`{metric}`" not in api_doc]
    assert missing == []


def test_api_spec_documents_quantity_sample_exceptions_and_workout_nested_fields():
    api_doc = Path("API.md").read_text()

    assert "`apple_stand_time` stays in `quantity_samples`" in api_doc
    assert "`distance_cycling`" in api_doc
    assert "`distance_wheelchair`" in api_doc
    assert "`heartRateData`" in api_doc
    assert "`route`" in api_doc
    assert "not persisted by this small-footprint server" in api_doc


def test_api_spec_documents_category_sample_wire_fields():
    api_doc = Path("API.md").read_text()

    assert "`endDate`" in api_doc
    assert "`rawValue`" in api_doc
    assert "`end_date`" not in api_doc
    assert "duration in seconds" in api_doc
    assert "raw HealthKit category value" in api_doc


def test_api_spec_documents_ecg_as_accepted_but_not_persisted():
    api_doc = Path("API.md").read_text()
    compact_doc = " ".join(api_doc.split())

    assert "`ecg` batches are accepted for compatibility" in compact_doc
    assert "ECG records are not persisted by this small-footprint server" in compact_doc


def test_schema_declares_idempotency_constraints_for_retry_safe_sync():
    schema = Path("db/schema.sql").read_text()

    # Unique indexes are widened with owner_id for multi-user support;
    # the original (device_id, start/time) prefix is preserved so retries
    # from a single owner remain idempotent.
    assert "uq_sleep_sessions_device_start" in schema
    assert "sleep_sessions (device_id, start_time, owner_id)" in schema
    assert "uq_sleep_stages" in schema
    assert "sleep_stages (time, device_id, stage, owner_id)" in schema
    assert "uq_workouts_device_start" in schema
    assert "workouts (device_id, start_time, owner_id)" in schema
    assert "idx_raw_ingestion_log_ingested_at" in schema


def test_schema_declares_phase_1_5_analysis_tables_for_fresh_installs():
    schema = Path("db/schema.sql").read_text()

    assert "CREATE TABLE analysis_runs" in schema
    assert "CREATE TABLE analysis_findings" in schema
    assert "CREATE TABLE analysis_insights" in schema
    assert "idx_insights_type_created" in schema


def test_phase_5g_analysis_tables_carry_owner_and_workspace_ids():
    """Phase 5G migration 005 retrofitted owner_id + workspace_id onto
    the three analysis tables (analysis_runs / findings / insights).
    Fresh installs must include both columns from db/schema.sql; this
    test pins both halves.
    """
    schema = Path("db/schema.sql").read_text()
    migration = Path("db/migrations/005_analysis_owner.sql").read_text()

    for table in ("analysis_runs", "analysis_findings", "analysis_insights"):
        # Fresh-install schema declares both columns inline on the table.
        assert table in schema
        # Heuristic: each table block is followed by both column lines
        # before the next CREATE/CREATE INDEX. Use a window.
        start = schema.index(f"CREATE TABLE {table} (")
        end = schema.index(");", start)
        block = schema[start:end]
        assert "owner_id" in block, f"{table} missing owner_id in fresh schema"
        assert "workspace_id" in block, f"{table} missing workspace_id in fresh schema"

    # Migration retrofits both columns onto each table.
    for table in ("analysis_runs", "analysis_findings", "analysis_insights"):
        assert f"ALTER TABLE {table}" in migration
    assert "owner_id UUID NOT NULL" in migration
    assert "workspace_id UUID NOT NULL" in migration
    # And it ships the per-owner read indexes the dashboard will want.
    assert "idx_runs_owner_started" in migration
    assert "idx_findings_owner_created" in migration
    assert "idx_insights_owner_type_created" in migration


def test_docs_document_existing_install_migration_flow():
    # The migration flow moved out of README.md into the operations docs
    # during the docs restructure.
    doc = Path("docs/operations/backup-and-migrations.md").read_text()

    assert "db/migrations/001_audit_hardening.sql" in doc
    assert "db/migrations/002_analysis_tables.sql" in doc
    assert "db/migrations/" in doc
    assert "docker compose run --rm migrate" in doc
    assert "schema_migrations" in doc


def test_phase_7a_agent_runtime_tables_declared_in_schema_and_migration():
    """Phase 7-A: 006_agent_runtime.sql adds the AgentRun ledger tables
    (agent_runs, action_proposals, action_decisions, action_executions,
    agent_events, agent_artifacts). Fresh installs must include all six
    inline in db/schema.sql with owner_id + workspace_id on each;
    existing installs apply the migration which uses identical column
    shapes. This test pins both halves.
    """
    schema = Path("db/schema.sql").read_text()
    migration = Path("db/migrations/006_agent_runtime.sql").read_text()

    expected_tables = (
        "agent_runs",
        "action_proposals",
        "action_decisions",
        "action_executions",
        "agent_events",
        "agent_artifacts",
    )

    for table in expected_tables:
        # Fresh-install schema declares the table inline.
        marker = f"CREATE TABLE {table} ("
        assert marker in schema, f"db/schema.sql missing {table}"

        # Fresh-install table block carries both ownership columns.
        start = schema.index(marker)
        # Use the next `);` as the table-block terminator. Index defs
        # follow outside the block — they aren't required to mention
        # ownership.
        end = schema.index(");", start)
        block = schema[start:end]
        assert "owner_id" in block, f"{table} missing owner_id in fresh schema"
        assert "workspace_id" in block, f"{table} missing workspace_id in fresh schema"

        # Migration creates the same table additively.
        migration_marker = f"CREATE TABLE IF NOT EXISTS {table} ("
        assert migration_marker in migration, (
            f"006_agent_runtime.sql missing {table} (additive CREATE)"
        )

    # The migration enables pgcrypto so gen_random_uuid() works on
    # existing installs that did not have the extension.
    assert "CREATE EXTENSION IF NOT EXISTS pgcrypto" in migration

    # Phase 7-D anomaly-watcher dedup hook: partial unique index on
    # idempotency_key (NULL allowed; uniqueness enforced when set).
    assert "uq_action_proposals_idempotency_key" in migration
    assert "WHERE idempotency_key IS NOT NULL" in migration

    # Per-owner read indexes the dashboard + Phase 7-E routes will use.
    assert "idx_agent_runs_owner_started" in migration
    assert "idx_action_proposals_owner_proposed" in migration
    assert "idx_agent_events_owner_emitted" in migration

    # The updated_at trigger lives on agent_runs (matches the pipeline_runs
    # pattern). Other agent tables are append-only — no trigger needed.
    assert "agent_runs_set_updated_at" in migration
    assert "agent_runs_updated_at" in migration


def test_phase_7a_agent_event_kinds_match_pydantic_contract():
    """The CHECK constraint on agent_events.kind must enumerate every
    AgentEvent kind from packages/py/contracts/agents.py. A new event
    kind added to the Pydantic Literal without a migration would be
    rejected at the DB layer — this test catches the drift before
    runtime does.
    """
    from contracts.agents import AgentEvent

    # Pydantic Literal types expose their values via the model's field.
    kinds_in_contract = set(AgentEvent.model_fields["kind"].annotation.__args__)
    migration = Path("db/migrations/006_agent_runtime.sql").read_text()

    for kind in kinds_in_contract:
        assert f"'{kind}'" in migration, (
            f"006_agent_runtime.sql CHECK constraint missing kind={kind!r}; "
            "Pydantic AgentEvent declares it but the DB will reject inserts."
        )


# ──────────────────────────────────────────────────────────────────────
# Phase 5G: lifespan-state assertion guards a future regression that
# silently drops a required app.state attribute.
# ──────────────────────────────────────────────────────────────────────


def test_assert_lifespan_state_passes_when_all_attrs_present():
    """The happy path: every required attribute is populated."""
    from types import SimpleNamespace

    from server.main import _REQUIRED_STATE_ATTRS, _assert_lifespan_state

    fake_state = SimpleNamespace(**{name: object() for name in _REQUIRED_STATE_ATTRS})
    fake_app = SimpleNamespace(state=fake_state)

    # Must not raise.
    _assert_lifespan_state(fake_app)


def test_assert_lifespan_state_raises_when_attr_missing():
    """A future regression that omits ``session_factory`` is caught at boot."""
    from types import SimpleNamespace

    from server.main import _REQUIRED_STATE_ATTRS, _assert_lifespan_state

    # Drop session_factory specifically (the audit's M6 example).
    present = {name: object() for name in _REQUIRED_STATE_ATTRS if name != "session_factory"}
    fake_state = SimpleNamespace(**present)
    fake_app = SimpleNamespace(state=fake_state)

    with pytest.raises(RuntimeError, match=r"session_factory"):
        _assert_lifespan_state(fake_app)


# ─── Sync run summaries (migration 026): a run that sent nothing still exists ──


_SUMMARY_ROW_ZERO = {
    "sync_run_id": "run-zero",
    "client_platform": "ios",
    "client_app_version": "1.8.0",
    "trigger": "observer",
    "intent": "latest_changes",
    "outcome": "completed",
    "delivery": "none",
    "records_sent": 0,
    "metrics_checked": ["dietary_water", "heart_rate", "step_count"],
    "metrics_with_changes": [],
    "error_class": None,
    "client_started_at": "2026-05-24T09:00:00Z",
    "client_completed_at": "2026-05-24T09:00:04Z",
    "received_at": "2026-05-24T09:00:05Z",
    "updated_at": "2026-05-24T09:00:05Z",
}


class _SummaryAwareSession(LatestSyncRunSession):
    """LatestSyncRunSession (receipt run ``run-latest`` closed 07:13:22) plus a
    configurable healthsave_sync_run_summaries table."""

    def __init__(self, summary_rows: list[dict] | None = None, receipts: bool = True):
        super().__init__()
        self.summary_rows = summary_rows or []
        self.receipts = receipts

    async def execute(self, statement, params=None):
        sql = " ".join(str(statement).split())
        if "FROM healthsave_sync_run_summaries" in sql:
            self.calls.append((sql, params or {}))
            if "WHERE sync_run_id = :sync_run_id" in sql:
                wanted = (params or {}).get("sync_run_id")
                row = next((r for r in self.summary_rows if r["sync_run_id"] == wanted), None)
                return FakeResult(row=row)
            return FakeResult(row=self.summary_rows[0] if self.summary_rows else None)
        if sql.startswith("INSERT INTO healthsave_sync_run_summaries"):
            self.calls.append((sql, params or {}))
            return FakeResult(
                row={"received_at": "2026-05-24T09:00:05Z", "updated_at": "2026-05-24T09:00:05Z"}
            )
        if not self.receipts and "healthsave_sync_receipts" in sql:
            self.calls.append((sql, params or {}))
            return FakeResult()
        return await super().execute(statement, params)


@pytest.mark.asyncio
async def test_latest_sync_run_prefers_a_newer_zero_delivery_run_over_older_receipts():
    """The run that checked everything at 09:00 and sent nothing IS the latest
    run — not the 07:13 run that happened to deliver batches."""
    from storage.timescale import sync_receipts

    result = await sync_receipts.latest_sync_run(_SummaryAwareSession([_SUMMARY_ROW_ZERO]))

    assert result["status"] == "ok"
    assert result["sync_run_id"] == "run-zero"
    assert result["evidence"] == "run_summary"
    assert result["batches_seen"] == 0
    assert result["records_accepted"] == 0
    assert result["records_inserted_new"] == 0
    assert result["records_deduped_existing"] == 0
    assert result["storage_result_level"] == "inserted_vs_existing"
    assert result["metrics"] == []
    assert result["latest_sample_time"] is None
    # Server-stamped close, never the client clock.
    assert result["completed_at"] == "2026-05-24T09:00:05Z"
    assert result["run_summary"]["metrics_checked"] == ["dietary_water", "heart_rate", "step_count"]
    assert result["run_summary"]["delivery"] == "none"


@pytest.mark.asyncio
async def test_latest_sync_run_keeps_the_receipt_run_when_its_summary_is_older():
    from storage.timescale import sync_receipts

    older = {**_SUMMARY_ROW_ZERO, "sync_run_id": "run-older", "received_at": "2026-05-24T06:00:00Z"}
    result = await sync_receipts.latest_sync_run(_SummaryAwareSession([older]))

    assert result["sync_run_id"] == "run-latest"
    assert result["evidence"] == "delivery_receipts"
    assert result["records_accepted"] == 488
    assert result["run_summary"] is None


@pytest.mark.asyncio
async def test_latest_sync_run_merges_receipts_and_summary_for_the_same_run():
    from storage.timescale import sync_receipts

    same = {
        **_SUMMARY_ROW_ZERO,
        "sync_run_id": "run-latest",
        "delivery": "foreground",
        "records_sent": 512,
        "metrics_with_changes": ["heart_rate"],
        "received_at": "2026-05-24T07:13:30Z",
    }
    result = await sync_receipts.latest_sync_run(_SummaryAwareSession([same]))

    assert result["sync_run_id"] == "run-latest"
    assert result["evidence"] == "delivery_receipts+run_summary"
    assert result["records_accepted"] == 488, "receipt totals stay authoritative"
    assert result["run_summary"]["records_sent"] == 512
    assert result["run_summary"]["metrics_with_changes"] == ["heart_rate"]


@pytest.mark.asyncio
async def test_latest_sync_run_is_unchanged_without_any_summary_rows():
    """Pre-026 databases and servers nobody has PUT to: byte-for-byte the old answer
    plus the two additive keys."""
    from storage.timescale import sync_receipts

    result = await sync_receipts.latest_sync_run(_SummaryAwareSession([]))

    assert result["sync_run_id"] == "run-latest"
    assert result["evidence"] == "delivery_receipts"
    assert result["run_summary"] is None


@pytest.mark.asyncio
async def test_latest_sync_run_reports_empty_only_when_neither_table_has_a_run():
    from storage.timescale import sync_receipts

    result = await sync_receipts.latest_sync_run(_SummaryAwareSession([], receipts=False))

    assert result["status"] == "empty"


@pytest.mark.asyncio
async def test_sync_run_by_id_reports_a_zero_delivery_run_as_complete_not_empty():
    """iOS treats ``status: empty`` as "no receipt yet" and keeps waiting; a run
    the client closed with nothing to send is complete and must say so."""
    from storage.timescale import sync_receipts

    result = await sync_receipts.sync_run(
        _SummaryAwareSession([_SUMMARY_ROW_ZERO], receipts=False), "run-zero"
    )

    assert result["status"] == "ok"
    assert result["verification_level"] == "run_summary"
    assert result["evidence"] == "run_summary"
    assert result["summary"]["batches_seen"] == 0
    assert result["summary"]["records_accepted"] == 0
    assert result["per_metric"] == {}
    assert result["completed_at"] == "2026-05-24T09:00:05Z"
    assert result["run_summary"]["outcome"] == "completed"


@pytest.mark.asyncio
async def test_sync_run_by_id_stays_empty_for_a_run_nobody_has_heard_of():
    from storage.timescale import sync_receipts

    result = await sync_receipts.sync_run(_SummaryAwareSession([], receipts=False), "run-ghost")

    assert result["status"] == "empty"


@pytest.mark.asyncio
async def test_sync_run_by_id_attaches_the_summary_to_a_receipt_run():
    from storage.timescale import sync_receipts

    same = {**_SUMMARY_ROW_ZERO, "sync_run_id": "run-abc", "delivery": "foreground"}

    class _Both(SpecificSyncRunSession):
        async def execute(self, statement, params=None):
            sql = " ".join(str(statement).split())
            if "FROM healthsave_sync_run_summaries" in sql:
                return FakeResult(row=same)
            return await super().execute(statement, params)

    result = await sync_receipts.sync_run(_Both(), "run-abc")

    assert result["verification_level"] == "delivery_receipt"
    assert result["evidence"] == "delivery_receipts+run_summary"
    assert result["summary"]["batches_seen"] == 3
    assert result["run_summary"]["delivery"] == "foreground"


@pytest.mark.asyncio
async def test_record_sync_run_summary_binds_sorted_unique_metric_names_and_parses_client_times():
    from storage.timescale import sync_receipts

    session = _SummaryAwareSession()
    ack = await sync_receipts.record_sync_run_summary(
        session,
        owner_id=UUID("00000000-0000-0000-0000-000000000001"),
        sync_run_id="run-zero",
        outcome="completed",
        delivery="none",
        records_sent=0,
        metrics_checked=["step_count", "heart_rate", "step_count"],
        metrics_with_changes=[],
        trigger="observer",
        intent="latest_changes",
        error_class=None,
        client_platform="ios",
        client_app_version="1.8.0",
        client_started_at="2026-05-24T09:00:00.000Z",
        client_completed_at="2026-05-24T09:00:04.000Z",
    )

    sql, params = next(
        c for c in session.calls if c[0].startswith("INSERT INTO healthsave_sync_run_summaries")
    )
    assert "ON CONFLICT (sync_run_id) DO UPDATE" in sql, "the PUT must be idempotent"
    assert params["metrics_checked"] == ["heart_rate", "step_count"]
    assert params["metrics_with_changes"] == []
    started = params["client_started_at"]
    assert started is not None and not isinstance(started, str), (
        "TIMESTAMPTZ columns need datetimes, not ISO strings (asyncpg refuses strings → 500)"
    )
    assert ack["status"] == "ok"
    assert ack["sync_run_id"] == "run-zero"
    assert ack["recorded"] is True
    assert ack["received_at"] == "2026-05-24T09:00:05Z"
