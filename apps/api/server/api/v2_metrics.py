"""GET ``/api/v2/metrics`` + ``/api/v2/metrics/{id}/series`` — the v2 read surface.

The single contract-first read API that both the standalone web dashboard and
the local LLM narrator query (Decision F: backend owns the ontology/series
shape; clients don't re-derive it). Additive, under the established
``/api/v2/`` namespace — no v1 surface touched.
"""

from __future__ import annotations

from datetime import UTC, datetime, time, timedelta
from typing import TYPE_CHECKING
from uuid import UUID

from contracts._base import DEFAULT_OWNER_ID, DEFAULT_WORKSPACE_ID
from contracts.aggregation import AggregationScope
from contracts.analytical_time import AnalyticalTime, analytical_day_bounds
from contracts.ontology import MetricDefinition, all_metrics, get_metric
from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.ext.asyncio import AsyncSession
from storage.defaults import (
    daily_bucket_query,
    observatory_settings_reader,
    time_series_query_service,
)
from storage.ports import (
    SERIES_ROW_LIMIT,
    DailyBucketQuery,
    ObservatorySettingsReader,
    TimeSeriesQueryService,
)

from .access import ReadOwner, principal_of
from .deps import get_session, verify_api_key

if TYPE_CHECKING:
    from storage.ports import DailyBucket

router = APIRouter(prefix="/api/v2")

# Depend on the read port; storage.defaults hides production adapter selection.
_REPO: TimeSeriesQueryService = time_series_query_service()
_DAILY: DailyBucketQuery = daily_bucket_query()
_SETTINGS: ObservatorySettingsReader = observatory_settings_reader()

RANGE_WINDOWS: dict[str, timedelta] = {
    "24h": timedelta(hours=24),
    "7d": timedelta(days=7),
    "30d": timedelta(days=30),
    "90d": timedelta(days=90),
    "1y": timedelta(days=365),
    # ``all`` returns everything we have for the metric. A floor of 1970 is
    # far enough for any health record; the upper bound stays ``now()`` so
    # series endpoints don't accidentally include future rows from bad clocks.
    "all": timedelta(days=365 * 50),
}

# One batch request replaces the dashboard's per-metric fan-out; the cap keeps
# a single request from scanning the whole registry (runtime-enforced so the
# OpenAPI snapshot stays byte-identical, same convention as v2_export's clamp).
MAX_SERIES_BATCH_IDS = 24


def _metric_summary(metric: MetricDefinition) -> dict:
    return {
        "id": metric.id,
        "display_name": metric.display_name,
        "category": metric.category,
        "value_type": metric.value_type,
        "canonical_unit": metric.canonical_unit,
    }


async def _query_metric_points(
    session: AsyncSession,
    *,
    metric_id: str,
    start: datetime,
    end: datetime,
    stream_id: UUID | None,
    owner_id: UUID = DEFAULT_OWNER_ID,
):
    query = _REPO.query_series if stream_id is not None else _REPO.query_fused_series
    return await query(
        session,
        owner_id=owner_id,
        workspace_id=DEFAULT_WORKSPACE_ID,
        metric_id=metric_id,
        start=start,
        end=end,
        stream_id=stream_id,
    )


@router.get("/metrics")
async def list_metrics() -> list[dict]:
    """The full canonical metric catalog (ontology-driven, no DB hit)."""
    return [_metric_summary(metric) for metric in all_metrics()]


@router.get("/metrics/{metric_id}/series", dependencies=[Depends(verify_api_key)])
async def metric_series(
    metric_id: str,
    range: str = "7d",
    # Typed UUID: a malformed stream_id is a 422 at the edge instead of an
    # asyncpg DataError → deterministic 500 deep in the query (this repo has
    # been bitten by deterministic 500s before — clients retry them forever).
    stream_id: UUID | None = None,
    session: AsyncSession = Depends(get_session, scope="function"),
    owner_id: ReadOwner = DEFAULT_OWNER_ID,
) -> dict:
    """One metric's time-series over a multi-timescale window.

    ``stream_id`` optionally narrows the series to a single device stream
    (one physical emitter); omitted returns the fused series across all
    streams, unchanged.
    """
    metric = get_metric(metric_id)
    if metric is None:
        raise HTTPException(status_code=404, detail=f"unknown metric: {metric_id}")
    window = RANGE_WINDOWS.get(range)
    if window is None:
        raise HTTPException(
            status_code=422,
            detail=f"unknown range '{range}'; expected one of {sorted(RANGE_WINDOWS)}",
        )

    end = datetime.now(UTC)
    start = end - window
    points = await _query_metric_points(
        session,
        metric_id=metric_id,
        start=start,
        end=end,
        stream_id=stream_id,
        owner_id=owner_id,
    )
    item = {
        "metric": _metric_summary(metric),
        "range": range,
        "start": start.isoformat(),
        "end": end.isoformat(),
        "points": _point_dicts(points),
    }
    await _add_day_totals(session, [item], owner_id, start, end, stream_id)
    return item


def _day_entry(value: float, stream: str | None, source: str, scope: str) -> dict:
    return {
        "value": value,
        "stream_id": stream,
        "source_id": source,
        "aggregation_scope": (
            AggregationScope.DEVICE_DAY_TOTAL
            if scope == AggregationScope.INTERVAL_COMPONENT
            else scope
        ),
    }


def _choose_total(rows: list[tuple[DailyBucket, float]]) -> dict:
    """Choose a single device for this date, independently of other dates."""
    apple = AggregationScope.OWNER_ALL_SOURCE_DAY_TOTAL
    if any(b.aggregation_scope == apple for b, _ in rows):
        # The iPhone includes its apps and rings, but not an Android phone.
        rows = [
            (b, v) for b, v in rows if b.aggregation_scope == apple or b.phone_total is not None
        ]
    else:
        # A device's own snapshot replaces its components, even if smaller.
        snapshots = {
            b.stream_id or b.source_id
            for b, _ in rows
            if b.aggregation_scope != AggregationScope.INTERVAL_COMPONENT
            or b.phone_total is not None
        }
        rows = [
            (b, v)
            for b, v in rows
            if b.aggregation_scope != AggregationScope.INTERVAL_COMPONENT
            or b.phone_total is not None
            or (b.stream_id or b.source_id) not in snapshots
        ]
    chosen, value = max(
        rows,
        key=lambda pair: (
            pair[1],
            pair[0].aggregation_scope == apple,
            pair[0].stream_id or pair[0].source_id,
        ),
    )
    return _day_entry(value, chosen.stream_id, chosen.source_id, chosen.aggregation_scope)


def _day_totals(buckets: list[DailyBucket], stream_id: UUID | None) -> dict:
    by_day = {}
    for bucket in buckets:
        if stream_id is not None and bucket.stream_id != str(stream_id):
            continue
        _, value = daily_value(bucket, "sum")
        if value is not None:
            by_day.setdefault(bucket.day, []).append((bucket, value))
    return {day.isoformat(): _choose_total(rows) for day, rows in sorted(by_day.items())}


async def _add_day_totals(
    session: AsyncSession,
    series: list[dict],
    owner_id: UUID,
    start: datetime,
    end: datetime,
    stream_id: UUID | None,
) -> None:
    """Give one total per date where the readings do not hold it already.

    Two kinds of home need it: one with an Android phone, and one that sent only
    parts of a day (single walks). An iPhone's own day totals stand in ``points``.
    """
    wanted = {item["metric"]["id"] for item in series if "metric" in item}
    if not wanted:
        return
    days = await _DAILY.query_phone_days(
        session, owner_id=owner_id, metric_ids=wanted, start=start, end=end
    )
    parts = {item["metric"]["id"] for item in series if "metric" in item and _only_parts(item)}
    if not days and not parts:
        return
    config = await _owner_analytical_time(session, owner_id)
    today = end.astimezone(config.zone).date()
    first = today - (end - start)
    for item in series:
        metric_id = item.get("metric", {}).get("id")
        phones = days.get(metric_id) or {}
        if stream_id is not None and str(stream_id) not in phones:
            phones = {}
        if not phones and metric_id not in parts:
            continue
        window = dict(
            owner_id=owner_id,
            workspace_id=DEFAULT_WORKSPACE_ID,
            metric_id=metric_id,
            start=datetime.combine(first, time(), config.zone),
            end=end,
            time_zone=config.time_zone,
        )
        totals = {}
        if len(phones) == 1:
            stream, values = next(iter(phones.items()))
            source = await _DAILY.sole_phone_source(
                session, **window, stream_id=stream, days=set(values)
            )
            if source is not None:
                totals = {
                    day.isoformat(): _day_entry(
                        value, stream, source, AggregationScope.DEVICE_DAY_TOTAL
                    )
                    for day, value in values.items()
                }
        if not totals:
            # A day's total counts from midnight, as in ``/daily?activity_totals=true``.
            buckets = await _DAILY.query_daily_buckets(session, **window, day_boundary_minutes=0)
            totals = _day_totals([b for b in buckets if first <= b.day <= today], stream_id)
        if totals:
            item.update({"day_totals": totals, "phone_today": today.isoformat()})


def _point_dicts(points) -> list[dict]:
    return [
        {
            "t": point.t.isoformat(),
            "interval_end": point.interval_end.isoformat(),
            "value": point.value,
            "code": point.code,
            "unit": point.unit,
            "source_id": point.source_id,
            "stream_id": point.stream_id,
            "confidence": point.confidence,
            "semantic_key": point.semantic_key,
            "aggregation_scope": point.aggregation_scope,
            "is_primary": point.is_primary,
            # Per-sample capture context (Plan 2026-09-03): the local UTC
            # offset and HR motion context the v2 ingest stamped into
            # provenance. Null for v1 rows and families without the keys.
            "tz_offset_minutes": point.tz_offset_minutes,
            "motion_context": point.motion_context,
        }
        for point in points
    ]


async def _batch_series_fused(
    session: AsyncSession,
    metric_ids: list[str],
    *,
    start: datetime,
    end: datetime,
    owner_id: UUID = DEFAULT_OWNER_ID,
) -> list[dict]:
    """Assemble the batch route's ``series`` list via one fused multi-metric read.

    Resolves known vs. unknown metric ids first (unknown ids keep the
    unchanged ``{"metric_id", "error"}`` shape), then issues a single
    :meth:`TimeSeriesQueryService.query_fused_series_many` call for the known
    ids — replacing the N sequential per-id awaits this route used to run —
    then reassembles items in the caller's original ``metric_ids`` order. A
    known metric with no rows in range gets ``points: []``.
    """
    known: dict[str, MetricDefinition] = {}
    for metric_id in metric_ids:
        metric = get_metric(metric_id)
        if metric is not None:
            known[metric_id] = metric

    points_by_metric = await _REPO.query_fused_series_many(
        session,
        owner_id=owner_id,
        workspace_id=DEFAULT_WORKSPACE_ID,
        metric_ids=list(known),
        start=start,
        end=end,
    )

    series: list[dict] = []
    for metric_id in metric_ids:
        metric = known.get(metric_id)
        if metric is None:
            series.append({"metric_id": metric_id, "error": "unknown metric"})
            continue
        points = points_by_metric.get(metric_id, [])
        series.append({"metric": _metric_summary(metric), "points": _point_dicts(points)})
    return series


@router.get("/series", dependencies=[Depends(verify_api_key)])
async def metric_series_batch(
    ids: str,
    range: str = "7d",
    stream_id: UUID | None = None,
    session: AsyncSession = Depends(get_session, scope="function"),
    owner_id: ReadOwner = DEFAULT_OWNER_ID,
) -> dict:
    """Many metrics' time-series in one request (the dashboard's grid fetch).

    ``ids`` is a comma-separated list of metric ids. Unknown ids come back as
    per-item ``{"metric_id", "error"}`` entries instead of failing the whole
    request, so one bad id can't blank a dashboard. Each known item carries
    the exact shape of ``/metrics/{id}/series`` minus the redundant
    range/start/end (hoisted to the envelope).
    """
    window = RANGE_WINDOWS.get(range)
    if window is None:
        raise HTTPException(
            status_code=422,
            detail=f"unknown range '{range}'; expected one of {sorted(RANGE_WINDOWS)}",
        )
    metric_ids = list(dict.fromkeys(part.strip() for part in ids.split(",") if part.strip()))
    if not metric_ids:
        raise HTTPException(status_code=422, detail="ids must name at least one metric")
    if len(metric_ids) > MAX_SERIES_BATCH_IDS:
        raise HTTPException(
            status_code=422,
            detail=f"too many ids ({len(metric_ids)}); max {MAX_SERIES_BATCH_IDS} per request",
        )

    end = datetime.now(UTC)
    start = end - window
    if stream_id is None:
        # Dashboard path: one fused multi-metric query instead of N serialized awaits.
        series = await _batch_series_fused(
            session, metric_ids, start=start, end=end, owner_id=owner_id
        )
    else:
        # Single-stream narrowing is rare and uses the non-fused per-id query path;
        # out of scope for the batch fusion above.
        series = []
        for metric_id in metric_ids:
            metric = get_metric(metric_id)
            if metric is None:
                series.append({"metric_id": metric_id, "error": "unknown metric"})
                continue
            points = await _query_metric_points(
                session,
                metric_id=metric_id,
                start=start,
                end=end,
                stream_id=stream_id,
                owner_id=owner_id,
            )
            series.append({"metric": _metric_summary(metric), "points": _point_dicts(points)})
    await _add_day_totals(session, series, owner_id, start, end, stream_id)
    return {
        "range": range,
        "start": start.isoformat(),
        "end": end.isoformat(),
        "series": series,
    }


def _has_day_total(metric: MetricDefinition) -> bool:
    return metric.category == "activity" and metric.aggregation.default_rollup == "sum"


def _only_parts(item: dict) -> bool:
    """Readings of an added-up activity metric, and no iPhone day total among them."""
    metric = get_metric(item["metric"]["id"])
    return (
        metric is not None
        and _has_day_total(metric)
        and bool(item["points"])
        and all(
            point["aggregation_scope"] != AggregationScope.OWNER_ALL_SOURCE_DAY_TOTAL
            for point in item["points"]
        )
    )


async def _owner_analytical_time(session: AsyncSession, owner_id: UUID) -> AnalyticalTime:
    """The owner's own setting, else the primary person's, else the default."""
    for candidate in dict.fromkeys((owner_id, DEFAULT_OWNER_ID)):
        settings = await _SETTINGS.get(session, owner_id=candidate)
        if settings is not None:
            return AnalyticalTime(settings.time_zone, settings.day_boundary_minutes)
    return AnalyticalTime()


def daily_window_start(end: datetime, window: timedelta, config: AnalyticalTime) -> datetime:
    """Start of the range's first local day, so the first bucket is a whole day."""
    boundary = timedelta(minutes=config.day_boundary_minutes)
    first_day = (end.astimezone(config.zone) - boundary - window).date()
    return analytical_day_bounds(first_day, config)[0].astimezone(config.zone)


def daily_value(bucket: DailyBucket, rollup: str) -> tuple[str, float | None]:
    """Which number of a day's bucket stands for the day, and under what name.

    A day total (any scope but ``interval_component``) is already the day's
    number: it is shown as sent (the newest copy), never added up. Readings
    follow the metric's own rollup. For an Android day the settled total
    takes precedence over a raw sum that could include two tracking apps.
    """
    if bucket.phone_total is not None:
        return "phone_day_total", bucket.phone_total
    if bucket.aggregation_scope != AggregationScope.INTERVAL_COMPONENT:
        return "day_total", bucket.latest
    picks = {
        "latest": bucket.latest,
        "mean": bucket.mean,
        "sum": bucket.sum,
        "min": bucket.min,
        "max": bucket.max,
        "count": float(bucket.count),
    }
    if rollup not in picks:
        return "none", None
    return rollup, picks[rollup]


@router.get("/metrics/{metric_id}/daily", dependencies=[Depends(verify_api_key)])
async def metric_daily(
    metric_id: str,
    range: str = "30d",
    session: AsyncSession = Depends(get_session, scope="function"),
    owner_id: ReadOwner = DEFAULT_OWNER_ID,
    request: Request = None,  # type: ignore[assignment]  # injected by FastAPI
    activity_totals: bool = False,
) -> dict:
    """One metric over a whole range: one bucket per local day and per device.

    The series routes return at most the newest ``row_limit`` readings, so a
    long range of a dense metric loses its older part. This route has no row
    limit: each bucket covers one calendar day (in the owner's time zone) of
    one source, device stream, aggregation scope and unit. Buckets are never
    merged across devices or scopes. ``value`` is the day's number under
    ``rollup`` (the metric's rollup, or ``day_total`` for a day total sent by
    a phone); ``mean``/``min``/``max``/``sum``/``latest`` are all given too.
    """
    metric = get_metric(metric_id)
    if metric is None:
        raise HTTPException(status_code=404, detail=f"unknown metric: {metric_id}")
    window = RANGE_WINDOWS.get(range)
    if window is None:
        raise HTTPException(
            status_code=422,
            detail=f"unknown range '{range}'; expected one of {sorted(RANGE_WINDOWS)}",
        )

    principal = principal_of(request)
    inherited = False
    if principal and principal.bound and owner_id != DEFAULT_OWNER_ID:
        own = await _SETTINGS.get(session, owner_id=owner_id)
        inherited = own is None
        config = (
            AnalyticalTime(own.time_zone, own.day_boundary_minutes)
            if own is not None
            else await _owner_analytical_time(session, DEFAULT_OWNER_ID)
        )
    else:
        config = await _owner_analytical_time(session, owner_id)
    rollup = metric.aggregation.default_rollup
    include_totals = activity_totals and _has_day_total(metric)
    if include_totals:
        config = AnalyticalTime(config.time_zone, 0)
    end = datetime.now(UTC)
    start = daily_window_start(end, window, config)
    buckets = await _DAILY.query_daily_buckets(
        session,
        owner_id=owner_id,
        workspace_id=DEFAULT_WORKSPACE_ID,
        metric_id=metric_id,
        start=start,
        end=end,
        time_zone=config.time_zone,
        day_boundary_minutes=config.day_boundary_minutes,
    )

    # Inherited days still follow the household clock. Even without the zone
    # name, frequent readings can reveal the UTC offset at day boundaries.
    def instant(value: datetime) -> str:
        return (value.astimezone(UTC) if inherited else value).isoformat()

    items = []
    for bucket in buckets:
        name, value = daily_value(bucket, rollup)
        items.append(
            {
                "day": bucket.day.isoformat(),
                "t": bucket.day.isoformat()
                if inherited
                else datetime.combine(bucket.day, time(0), tzinfo=config.zone).isoformat(),
                "source_id": bucket.source_id,
                "stream_id": bucket.stream_id,
                "aggregation_scope": bucket.aggregation_scope,
                "unit": bucket.unit,
                "rollup": name,
                "value": value,
                "count": bucket.count,
                "numeric_count": bucket.numeric_count,
                "mean": bucket.mean,
                "min": bucket.min,
                "max": bucket.max,
                "sum": bucket.sum,
                "latest": bucket.latest,
                "first_at": instant(bucket.first_at),
                "last_at": instant(bucket.last_at),
            }
        )
    activity = {}
    if include_totals:
        today = end.astimezone(config.zone).date()
        first = today - window
        activity = {
            "day_totals": _day_totals([b for b in buckets if first <= b.day <= today], None),
            "phone_today": today.isoformat(),
        }
    return {
        **activity,
        "metric": _metric_summary(metric),
        "range": range,
        "start": start.date().isoformat() if inherited else start.isoformat(),
        "end": end.isoformat(),
        "view": "daily",
        "time_zone": None if inherited else config.time_zone,
        "day_boundary_minutes": None if inherited else config.day_boundary_minutes,
        "row_limit": SERIES_ROW_LIMIT,
        "reading_count": sum(bucket.count for bucket in buckets),
        "buckets": items,
    }
