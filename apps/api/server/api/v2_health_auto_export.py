"""POST ``/api/v2/ingest/health-auto-export``: data from the app Health Auto Export.

The app is made by another company. Its body is read in
``normalization.health_auto_export`` and kept by
``storage.timescale.health_auto_export``; ``docs/capture/health-auto-export.md``
is the guide. A row that cannot be kept is named in the answer and never fails
the rest of the request.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from normalization.health_auto_export import (
    PLUGIN_ID,
    BodyError,
    count_rows,
    map_body,
    without_routes,
)
from plugin_sdk import SDK_VERSION
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession
from storage.timescale import health_auto_export as store
from storage.timescale.observatory_settings import saved_analytical_time

from ..ingestion.owner import OWNER_HEADER, participant_owner_id, resolve_owner_id
from .deps import get_session, verify_api_key
from .ingest import (
    INGEST_BATCHES,
    INGEST_DURATION,
    INGEST_ROWS,
    MAX_BATCH_SAMPLES,
    RAW_LOG_ORPHANED,
    _contains_non_finite,
    _is_transient_write_error,
    _schedule_anomaly_check_if_enabled,
)
from .swr import owner_cache_key, v2_read_cache

_log = logging.getLogger("healthsave.api.v2_health_auto_export")

router = APIRouter(prefix="/api/v2", dependencies=[Depends(verify_api_key)])


class LeftOut(BaseModel):
    name: str
    count: int
    reason: str


class HealthAutoExportAnswer(BaseModel):
    """What was kept. One record can hold several values, as blood pressure does."""

    status: str
    received: int
    stored: int
    left_out: list[LeftOut]


def _rejected(code: str, message: str) -> HTTPException:
    return HTTPException(
        status_code=422,
        detail={"status": "rejected", "error_code": code, "message": message},
    )


async def _body(request: Request) -> dict[str, Any]:
    try:
        body = await request.json()
    except (ValueError, RecursionError) as exc:
        raise HTTPException(status_code=400, detail="invalid JSON body") from exc
    try:
        rows = count_rows(body)
    except BodyError as exc:
        raise _rejected("wrong_shape", str(exc)) from exc
    if rows > MAX_BATCH_SAMPLES:
        raise _rejected(
            "batch_too_large",
            f"The request holds {rows} rows and this server takes {MAX_BATCH_SAMPLES} at once. "
            "Turn on Batch Requests in the app, or send fewer days at a time.",
        )
    if _contains_non_finite(body):
        raise _rejected("finite_number", "The request contains NaN or infinity as a number.")
    return body


@router.post("/ingest/health-auto-export", response_model=HealthAutoExportAnswer)
async def ingest_health_auto_export(
    request: Request,
    background_tasks: BackgroundTasks,
    session: AsyncSession = Depends(get_session, scope="function"),
) -> dict[str, Any]:
    """Take in one request of the app Health Auto Export (JSON, export version 2).

    Sending the same days again replaces them. A day HealthSave has sent too
    keeps HealthSave's data.
    """
    started = datetime.now(UTC)
    try:
        owner_id = participant_owner_id(request) or resolve_owner_id(
            request.headers.get(OWNER_HEADER)
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    body = await _body(request)
    kept = without_routes(body)
    try:
        mapped = map_body(
            body,
            grouping=request.headers.get("automation-aggregation"),
            config=await saved_analytical_time(session, owner_id=owner_id),
        )
        stored = await store.store(
            session, owner_id=owner_id, mapped=mapped, body=kept, sdk_version=str(SDK_VERSION)
        )
        await session.commit()
    except BodyError as exc:
        await session.rollback()
        raise _rejected("wrong_shape", str(exc)) from exc
    except Exception as exc:
        await session.rollback()
        RAW_LOG_ORPHANED.labels(metric=PLUGIN_ID).inc()
        try:
            await store.keep_request(session, kept, processed=False)
            await session.commit()
        except Exception:  # noqa: BLE001 - the first error is the one to report
            _log.warning("could not keep the failed request", exc_info=True)
            await session.rollback()
        if _is_transient_write_error(exc):
            raise
        _log.exception("Health Auto Export request could not be stored")
        raise _rejected(
            "unprocessable_samples", "The server could not store this request. Its log says why."
        ) from exc

    for key in ("canonical_coverage", "canonical_sources"):
        v2_read_cache.drop(owner_cache_key(key, owner_id))
    INGEST_DURATION.labels(metric=PLUGIN_ID).observe((datetime.now(UTC) - started).total_seconds())
    INGEST_ROWS.labels(metric=PLUGIN_ID).inc(stored)
    INGEST_BATCHES.labels(metric=PLUGIN_ID).inc()
    _schedule_anomaly_check_if_enabled(request, background_tasks, stored)
    return {
        "status": "processed",
        "received": mapped.received,
        "stored": stored,
        "left_out": mapped.left_out,
    }
