"""A day total is never negative or non-finite, on every path that stores one.

A day total is a sum of HealthKit samples, so it is never negative. It is
stored by (metric, date) and replaces the stored total, because today's total
grows during the day. On v1.6.10 a single step_count day total of -5 replaced
a stored 6000 (L-233, 2026-12-21), and the reply said nothing was rejected.

The check sits where the data is turned into stored rows, not at the wire, so
every way a day total can arrive is covered:

- ``daily_activity`` quantity rollups (step_count and its siblings), from
  either ``qty`` or a legacy date-only sample: the value is refused and
  counted in ``records_rejected``;
- ``activity_summaries`` fields: an impossible field is dropped and the stored
  value is kept (COALESCE), the rest of the summary is stored;
- the canonical observation store: the normalizer refuses the sample with a
  reason, whether the number came in ``qty`` or ``value``.

A zero total, a summary without ``qty``, and a negative value on a metric that
is not a day total keep working.
"""

from __future__ import annotations

import copy
import hashlib
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import server  # noqa: E402
from contracts._base import Provenance  # noqa: E402
from normalization import normalize_apple_batch  # noqa: E402
from normalization.mappers import (  # noqa: E402
    DAILY_ACTIVITY_QUANTITY_FIELDS,
    to_day_total_float,
    to_day_total_int,
)
from storage.timescale.measurements import (  # noqa: E402
    _activity_summary_field,
    _ingest_activity,
    _ingest_daily_quantity,
)

from tests.test_api_contract import FakeRequest, FakeResult, FakeSession  # noqa: E402

V2_STEPS = ROOT / "tests" / "fixtures" / "apple_healthsave_v2" / "step_count_batch.json"
V2_SUMMARY = ROOT / "tests" / "fixtures" / "apple_healthsave_v2" / "activity_summaries_batch.json"

IMPOSSIBLE = [
    -5,
    -0.5,
    "-5",
    float("nan"),
    float("inf"),
    float("-inf"),
    "Infinity",
    "NaN",
    -(10**400),
    10**400,
]


def _provenance() -> Provenance:
    return Provenance(
        source_plugin_id="apple_health",
        sdk_version="0.1.0",
        captured_at=datetime(2026, 12, 21, tzinfo=UTC),
    )


def _normalize(metric: str, sample: dict):
    return normalize_apple_batch(
        {"metric": metric, "samples": [sample]},
        source_id=UUID("11111111-1111-1111-1111-111111111111"),
        provenance=_provenance(),
    )


def _legacy_day_total(**extra) -> dict:
    return {"date": "2026-12-21", "source": "HealthKit Statistics", **extra}


# ─── converters ────────────────────────────────────────────────────────


@pytest.mark.parametrize("bad", IMPOSSIBLE, ids=repr)
def test_converters_refuse_an_impossible_total(bad) -> None:
    assert to_day_total_float(bad) is None
    assert to_day_total_int(bad) is None


@pytest.mark.parametrize("good, as_int", [(0, 0), (6000, 6000), ("6000", 6000), (12.7, 12)])
def test_converters_keep_a_real_total(good, as_int) -> None:
    assert to_day_total_float(good) == float(good)
    assert to_day_total_int(good) == as_int


def test_every_daily_activity_rollup_uses_a_day_total_converter() -> None:
    for column, converter in DAILY_ACTIVITY_QUANTITY_FIELDS.values():
        assert converter in (to_day_total_float, to_day_total_int), column


# ─── daily_activity quantity rollup ────────────────────────────────────


@pytest.mark.asyncio
@pytest.mark.parametrize("bad", IMPOSSIBLE, ids=repr)
async def test_impossible_rollup_is_rejected_and_writes_nothing(bad) -> None:
    session = FakeSession()
    result = await _ingest_daily_quantity(session, 7, "step_count", [_legacy_day_total(qty=bad)])
    assert result.rejected == 1
    assert session.insert_params_for("daily_activity") is None


@pytest.mark.asyncio
async def test_zero_rollup_is_stored() -> None:
    session = FakeSession()
    result = await _ingest_daily_quantity(session, 7, "step_count", [_legacy_day_total(qty=0)])
    assert result.rejected == 0
    assert session.insert_params_for("daily_activity")["steps"] == 0


@pytest.mark.asyncio
async def test_bad_rollup_does_not_take_its_good_neighbour_down() -> None:
    session = FakeSession()
    samples = [_legacy_day_total(qty=-5), _legacy_day_total(date="2026-12-20", qty=6480)]
    result = await _ingest_daily_quantity(session, 7, "step_count", samples)
    assert result.rejected == 1
    rows = session.all_insert_params_for("daily_activity")
    assert [r["steps"] for r in rows] == [6480]


# ─── activity_summaries ────────────────────────────────────────────────


@pytest.mark.parametrize("bad", [-5, -0.5, float("nan"), float("inf"), "-5", -(10**400)], ids=repr)
def test_impossible_summary_field_becomes_null(bad) -> None:
    assert _activity_summary_field(bad) is None


@pytest.mark.parametrize("kept", [0, 412, 31.5, "412", None])
def test_real_summary_field_is_kept_as_sent(kept) -> None:
    assert _activity_summary_field(kept) == kept


@pytest.mark.asyncio
async def test_summary_keeps_its_good_fields_and_the_stored_bad_one() -> None:
    session = FakeSession()
    sample = {"date": "2026-12-21", "activeEnergyBurned": -50, "appleExerciseTime": 31}
    result = await _ingest_activity(session, 7, [sample])
    assert result.rejected == 0
    row = session.insert_params_for("daily_activity")
    assert row["active_calories"] is None
    assert row["active_minutes"] == 31
    [sql] = [sql for sql, _ in session.calls if "INSERT INTO daily_activity" in sql]
    assert "COALESCE(EXCLUDED.active_calories, daily_activity.active_calories)" in sql


# ─── canonical normalizer ──────────────────────────────────────────────


@pytest.mark.parametrize("key", ["qty", "value"])
def test_normalizer_refuses_a_negative_day_total(key) -> None:
    result = _normalize("step_count", _legacy_day_total(**{key: -5}))
    assert result.observations == []
    assert [r.reason for r in result.rejections] == ["negative_day_total"]


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), "Infinity", "-Infinity"], ids=repr)
def test_normalizer_refuses_a_non_finite_quantity(bad) -> None:
    result = _normalize("step_count", _legacy_day_total(value=bad))
    assert result.observations == []
    assert [r.reason for r in result.rejections] == ["non_finite_value"]


def test_normalizer_does_not_crash_on_a_huge_integer() -> None:
    result = _normalize("step_count", _legacy_day_total(qty=-(10**400)))
    assert result.observations == []
    assert [r.reason for r in result.rejections] == ["missing_value"]


def test_normalizer_keeps_a_zero_day_total() -> None:
    result = _normalize("step_count", _legacy_day_total(qty=0))
    [observation] = result.observations
    assert observation.value.value == 0


def test_negative_value_on_a_metric_that_is_not_a_day_total_is_not_judged_here() -> None:
    result = _normalize(
        "body_temperature", {"date": "2026-12-21T03:00:00Z", "qty": -1.0, "unit": "degC"}
    )
    assert len(result.observations) == 1
    assert result.rejected == 0


# ─── v1 route (frozen POST /api/apple/batch) ───────────────────────────


@pytest.mark.asyncio
async def test_v1_route_counts_a_negative_day_total_as_rejected() -> None:
    session = FakeSession()
    payload = {"metric": "step_count", "samples": [_legacy_day_total(qty=-5)]}

    result = await server.apple_batch(FakeRequest(payload), session)

    assert result["records"] == 0
    assert session.insert_params_for("daily_activity") is None


# ─── v2 route (POST /api/v2/apple/batch) ───────────────────────────────


def _v2_session() -> FakeSession:
    class _RowcountResult(FakeResult):
        def __init__(self, rowcount: int):
            super().__init__()
            self.rowcount = rowcount

    class _Session(FakeSession):
        async def begin_nested(self):
            from unittest.mock import AsyncMock

            return AsyncMock()

        async def execute(self, statement, params=None):
            sql = " ".join(str(statement).split())
            if sql.startswith("UPDATE") and "'superseded'" in sql:
                self.calls.append((sql, params or {}))
                return _RowcountResult(rowcount=len((params or {}).get("uuids") or []))
            return await super().execute(statement, params)

    return _Session()


def _v2_request(payload: dict) -> FakeRequest:
    body = json.dumps(payload, separators=(",", ":")).encode()
    digest = "sha256:" + hashlib.sha256(body).hexdigest()
    return FakeRequest(
        payload,
        headers={
            "Idempotency-Key": digest,
            "X-HealthSave-Payload-Hash": digest,
            "X-HealthSave-Sync-Run-ID": "day-total-run",
            "X-HealthSave-Batch-ID": "day-total-batch",
            "X-HealthSave-Metric": payload["metric"],
            "X-HealthSave-Batch-Index": str(payload["batch_index"]),
            "X-HealthSave-Total-Batches": str(payload["total_batches"]),
            "X-HealthSave-Schema-Version": str(payload["schema_version"]),
        },
    )


def _v2_steps(qty) -> dict:
    payload = copy.deepcopy(json.loads(V2_STEPS.read_text()))
    payload["samples"][0]["qty"] = qty
    return payload


@pytest.mark.asyncio
async def test_v2_route_reports_a_negative_day_total_as_rejected() -> None:
    from server.api.v2_apple_batch import v2_apple_batch

    session = _v2_session()

    result = await v2_apple_batch(_v2_request(_v2_steps(-5)), None, session)

    assert result["records_rejected"] == 1, result
    assert session.insert_params_for("daily_activity") is None


@pytest.mark.asyncio
async def test_v2_route_still_stores_a_real_day_total() -> None:
    from server.api.v2_apple_batch import v2_apple_batch

    session = _v2_session()

    result = await v2_apple_batch(_v2_request(_v2_steps(8432)), None, session)

    assert result["status"] == "processed", result
    assert result["records_rejected"] == 0
    assert session.insert_params_for("daily_activity")["steps"] == 8432


@pytest.mark.asyncio
async def test_v2_route_summary_drops_only_the_impossible_field() -> None:
    from server.api.v2_apple_batch import v2_apple_batch

    payload = copy.deepcopy(json.loads(V2_SUMMARY.read_text()))
    payload["samples"][0]["activeEnergyBurned"] = -50
    session = _v2_session()

    result = await v2_apple_batch(_v2_request(payload), None, session)

    assert result["status"] == "processed", result
    row = session.insert_params_for("daily_activity")
    assert row["active_calories"] is None
    assert row["active_minutes"] == 31


@pytest.mark.asyncio
@pytest.mark.parametrize("version", [1, 2])
@pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf")])
@pytest.mark.parametrize("nested", [False, True])
async def test_non_finite_batch_refused_before_storage(version, bad, nested) -> None:
    from fastapi import HTTPException
    from server.api.v2_apple_batch import v2_apple_batch

    payload = _v2_steps(0)
    if nested:
        payload["samples"][0]["extra"] = [{"private-key": bad}]
    else:
        payload["samples"][0]["qty"] = bad
    session = _v2_session()
    with pytest.raises(HTTPException) as error:
        if version == 1:
            del payload["schema_version"]
            await server.apple_batch(FakeRequest(payload), session)
        else:
            await v2_apple_batch(_v2_request(payload), None, session)
    assert error.value.status_code == 422
    assert error.value.detail == [
        {
            "loc": ["samples", 0],
            "type": "finite_number",
            "msg": "Sample 1 contains NaN or infinity. Correct it and resend the batch.",
        }
    ]
    assert session.calls == []


@pytest.mark.parametrize("bad", ["NaN", "-Infinity", "inf", "1e400"])
def test_summary_drops_non_finite_text(bad) -> None:
    assert _activity_summary_field(bad) is None


@pytest.mark.asyncio
@pytest.mark.parametrize("metric", ["heart_rate", "blood_oxygen", "wrist_temperature", "body_mass"])
@pytest.mark.parametrize("bad", [float("nan"), float("-inf"), "Infinity", "1e400"])
async def test_legacy_writers_reject_non_finite_quantities(metric, bad) -> None:
    from storage.timescale.measurements import _ingest_metric

    session = FakeSession()
    sample = {"date": "2026-12-21T12:00:00Z", "qty": bad}
    result = await _ingest_metric(session, 7, metric, [sample])
    assert result.rejected == 1
    assert session.calls == []


@pytest.mark.asyncio
async def test_legacy_writer_keeps_signed_fraction_beside_bad_sample() -> None:
    from storage.timescale.measurements import _ingest_metric

    session = FakeSession()
    sample = {"date": "2026-12-21T12:00:00Z", "qty": -0.25}
    result = await _ingest_metric(
        session, 7, "wrist_temperature", [sample, {**sample, "qty": "NaN"}]
    )
    assert result.rejected == 1
    assert session.insert_params_for("body_temperature")["temp_celsius"] == -0.25
