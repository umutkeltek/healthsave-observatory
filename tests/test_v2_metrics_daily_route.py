"""v2 read API: ``/api/v2/metrics/{id}/daily`` — one bucket per day and per device.

The raw series route keeps the newest 5000 rows, so a long range of a dense
metric was cut to its last weeks. The daily route reads the whole range, one
bucket per local day, source, device stream and aggregation scope. These tests
pin what a bucket's value means; ``tests/e2e/test_daily_view_e2e.py`` proves
the SQL against TimescaleDB.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

import pytest
from contracts.analytical_time import AnalyticalTime
from fastapi import HTTPException
from server.api import v2_metrics
from storage.timescale.observations import (
    SERIES_ROW_LIMIT,
    CanonicalObservationRepository,
    DailyBucket,
)

_SOURCE = "11111111-1111-1111-1111-111111111111"
_WATCH = "22222222-2222-2222-2222-222222222222"
_RING = "33333333-3333-3333-3333-333333333333"
_DAY = date(2026, 3, 1)


def _bucket(
    *,
    stream_id: str | None,
    scope: str = "interval_component",
    count: int = 4,
    mean: float | None = 60.0,
    minimum: float | None = 50.0,
    maximum: float | None = 70.0,
    total: float | None = 240.0,
    latest: float | None = 65.0,
    day: date = _DAY,
    unit: str | None = "bpm",
) -> DailyBucket:
    return DailyBucket(
        day=day,
        source_id=_SOURCE,
        stream_id=stream_id,
        aggregation_scope=scope,
        unit=unit,
        count=count,
        numeric_count=count if mean is not None else 0,
        mean=mean,
        min=minimum,
        max=maximum,
        sum=total,
        latest=latest,
        first_at=datetime(2026, 3, 1, 6, tzinfo=UTC),
        last_at=datetime(2026, 3, 1, 20, tzinfo=UTC),
    )


class _FakeRepo:
    def __init__(self, buckets: list[DailyBucket]):
        self.buckets = buckets
        self.calls: list[dict] = []

    async def query_daily_buckets(self, session, **kwargs):
        self.calls.append(kwargs)
        return self.buckets


@pytest.fixture
def fake(monkeypatch):
    def install(
        buckets: list[DailyBucket], time_zone: str = "Europe/Zurich", boundary: int = 0
    ) -> _FakeRepo:
        repo = _FakeRepo(buckets)
        monkeypatch.setattr(v2_metrics, "_DAILY", repo)

        async def zone(session, owner_id):
            return AnalyticalTime(time_zone, boundary)

        monkeypatch.setattr(v2_metrics, "_owner_analytical_time", zone)
        return repo

    return install


@pytest.mark.asyncio
async def test_two_devices_stay_two_buckets_and_are_never_averaged(fake) -> None:
    fake(
        [
            _bucket(stream_id=_WATCH, mean=62.0),
            _bucket(stream_id=_RING, mean=51.0, count=2),
        ]
    )
    body = await v2_metrics.metric_daily("vital.heart_rate", range="all", session=None)
    assert "day_totals" not in body
    values = {b["stream_id"]: b["value"] for b in body["buckets"]}
    assert values == {_WATCH: 62.0, _RING: 51.0}
    assert all(b["rollup"] == "mean" for b in body["buckets"])


@pytest.mark.asyncio
async def test_a_sum_metric_sums_its_readings_and_a_day_total_stays_as_sent(fake) -> None:
    fake(
        [
            _bucket(stream_id=_WATCH, total=1000.0, latest=100.0, mean=100.0, unit="count"),
            _bucket(
                stream_id=None,
                scope="owner_all_source_day_total",
                count=2,
                total=16000.0,
                latest=8000.0,
                mean=8000.0,
                unit="count",
            ),
        ]
    )
    body = await v2_metrics.metric_daily("activity.steps", range="1y", session=None)
    by_scope = {b["aggregation_scope"]: b for b in body["buckets"]}
    assert by_scope["interval_component"]["rollup"] == "sum"
    assert by_scope["interval_component"]["value"] == 1000.0
    assert by_scope["owner_all_source_day_total"]["rollup"] == "day_total"
    assert by_scope["owner_all_source_day_total"]["value"] == 8000.0


@pytest.mark.parametrize(
    ("metric_id", "rollup", "expected"),
    [
        ("vital.heart_rate", "mean", 60.0),
        ("activity.steps", "sum", 240.0),
    ],
)
@pytest.mark.asyncio
async def test_the_value_follows_the_metric_rollup(fake, metric_id, rollup, expected) -> None:
    fake([_bucket(stream_id=_WATCH)])
    body = await v2_metrics.metric_daily(metric_id, range="all", session=None)
    assert body["buckets"][0]["rollup"] == rollup
    assert body["buckets"][0]["value"] == expected


def test_every_rollup_kind_picks_its_own_statistic() -> None:
    bucket = _bucket(stream_id=_WATCH)
    picks = {
        rollup: v2_metrics.daily_value(bucket, rollup)
        for rollup in ("latest", "mean", "sum", "min", "max", "count", "none")
    }
    assert picks == {
        "latest": ("latest", 65.0),
        "mean": ("mean", 60.0),
        "sum": ("sum", 240.0),
        "min": ("min", 50.0),
        "max": ("max", 70.0),
        "count": ("count", 4.0),
        "none": ("none", None),
    }
    total = _bucket(stream_id=None, scope="device_day_total")
    assert v2_metrics.daily_value(total, "sum") == ("day_total", 65.0)


@pytest.mark.asyncio
async def test_the_envelope_says_it_is_the_daily_view_and_counts_every_reading(fake) -> None:
    repo = fake(
        [
            _bucket(stream_id=_WATCH, count=4000),
            _bucket(stream_id=_WATCH, count=3000, day=date(2026, 3, 2)),
        ]
    )
    body = await v2_metrics.metric_daily("vital.heart_rate", range="1y", session=None)
    assert body["view"] == "daily"
    assert body["row_limit"] == SERIES_ROW_LIMIT == 5000
    assert body["reading_count"] == 7000
    assert body["time_zone"] == "Europe/Zurich"
    assert body["metric"]["id"] == "vital.heart_rate"
    first = body["buckets"][0]
    assert first["day"] == "2026-03-01"
    assert first["t"] == "2026-03-01T00:00:00+01:00"
    assert repo.calls[0]["time_zone"] == "Europe/Zurich"
    assert repo.calls[0]["metric_id"] == "vital.heart_rate"


def test_the_first_day_of_a_range_is_a_whole_local_day() -> None:
    zurich = ZoneInfo("Europe/Zurich")
    end = datetime(2026, 12, 9, 14, 0, tzinfo=UTC)
    start = v2_metrics.daily_window_start(
        end, timedelta(days=90), AnalyticalTime("Europe/Zurich", 0)
    )
    assert start == datetime(2026, 9, 10, 0, 0, tzinfo=zurich)
    assert start.isoformat() == "2026-09-10T00:00:00+02:00"
    tokyo = ZoneInfo("Asia/Tokyo")
    late = datetime(2026, 12, 9, 20, 0, tzinfo=UTC)
    config = AnalyticalTime("Asia/Tokyo", 0)
    assert v2_metrics.daily_window_start(late, timedelta(days=7), config) == datetime(
        2026, 12, 3, 0, 0, tzinfo=tokyo
    )


@pytest.mark.asyncio
async def test_the_route_reads_from_local_midnight(fake) -> None:
    repo = fake([], time_zone="America/New_York")
    body = await v2_metrics.metric_daily("activity.steps", range="90d", session=None)
    start = repo.calls[0]["start"]
    local = start.astimezone(ZoneInfo("America/New_York"))
    assert (local.hour, local.minute, local.second, local.microsecond) == (0, 0, 0, 0)
    assert body["start"] == start.isoformat()


@pytest.mark.asyncio
async def test_the_route_starts_days_where_the_person_starts_them(fake) -> None:
    repo = fake([], time_zone="America/New_York", boundary=240)
    body = await v2_metrics.metric_daily("vital.heart_rate", range="90d", session=None)
    call = repo.calls[0]
    assert call["day_boundary_minutes"] == 240
    assert body["day_boundary_minutes"] == 240
    assert call["start"].astimezone(ZoneInfo("America/New_York")).hour == 4


@pytest.mark.asyncio
async def test_unknown_metric_is_404_and_unknown_range_is_422(fake) -> None:
    fake([])
    with pytest.raises(HTTPException) as missing:
        await v2_metrics.metric_daily("vital.nope", range="all", session=None)
    assert missing.value.status_code == 404
    with pytest.raises(HTTPException) as bad_range:
        await v2_metrics.metric_daily("vital.heart_rate", range="5y", session=None)
    assert bad_range.value.status_code == 422


class _Result:
    def __init__(self, rows):
        self._rows = rows

    def mappings(self):
        return self

    def all(self):
        return self._rows


class _Session:
    def __init__(self, rows):
        self.rows = rows
        self.calls = []

    async def execute(self, statement, params=None):
        self.calls.append((str(statement), params))
        return _Result(self.rows)


@pytest.mark.asyncio
async def test_the_storage_read_groups_by_day_source_stream_scope_and_unit() -> None:
    row = {
        "day": _DAY,
        "source_id": UUID(_SOURCE),
        "stream_id": UUID(_WATCH),
        "aggregation_scope": "interval_component",
        "unit": "bpm",
        "reading_count": 3,
        "numeric_count": 3,
        "mean_value": 61.0,
        "min_value": 60.0,
        "max_value": 62.0,
        "sum_value": 183.0,
        "latest_value": 62.0,
        "first_at": datetime(2026, 3, 1, 6, tzinfo=UTC),
        "last_at": datetime(2026, 3, 1, 8, tzinfo=UTC),
    }
    session = _Session([row])
    buckets = await CanonicalObservationRepository().query_daily_buckets(
        session,
        owner_id=UUID(_SOURCE),
        workspace_id=UUID(_SOURCE),
        metric_id="vital.heart_rate",
        start=datetime(2026, 1, 1, tzinfo=UTC),
        end=datetime(2026, 12, 1, tzinfo=UTC),
        time_zone="Europe/Zurich",
    )
    sql, params = session.calls[0]
    group_by = sql.split("GROUP BY", 1)[1].split("ORDER BY", 1)[0]
    for column in ("day", "source_id", "stream_id", "aggregation_scope", "canonical_unit"):
        assert column in group_by
    assert "LIMIT" not in sql
    assert "make_interval(hours => 12, mins => :day_boundary_minutes)" in sql
    assert "WHERE day >= ((CAST(:start AS timestamptz) AT TIME ZONE :time_zone)" in sql
    assert params["time_zone"] == "Europe/Zurich"
    assert buckets[0] == DailyBucket(
        day=_DAY,
        source_id=_SOURCE,
        stream_id=_WATCH,
        aggregation_scope="interval_component",
        unit="bpm",
        count=3,
        numeric_count=3,
        mean=61.0,
        min=60.0,
        max=62.0,
        sum=183.0,
        latest=62.0,
        first_at=datetime(2026, 3, 1, 6, tzinfo=UTC),
        last_at=datetime(2026, 3, 1, 8, tzinfo=UTC),
    )


def test_the_web_switches_to_the_daily_view_at_the_server_row_limit() -> None:
    from pathlib import Path

    api_ts = Path(__file__).resolve().parents[1] / "apps/web/app/lib/api.ts"
    assert f"export const SERIES_ROW_LIMIT = {SERIES_ROW_LIMIT};" in api_ts.read_text()


@pytest.mark.parametrize("sole_phone", [True, False])
@pytest.mark.parametrize("saved", [True, False])
@pytest.mark.parametrize("zone,hour", [("Europe/Istanbul", 2), ("America/Los_Angeles", 18)])
async def test_phone_today_follows_midnight_even_with_a_four_am_boundary(
    monkeypatch, saved, zone, hour, sole_phone
):
    owner = UUID(_SOURCE)
    now = datetime(2026, 3, 1, hour, tzinfo=ZoneInfo(zone)).astimezone(UTC)
    assert now.date() != _DAY

    async def settings(session, *, owner_id):
        if owner_id == owner:
            return AnalyticalTime(zone, 240) if saved else None
        assert owner_id == v2_metrics.DEFAULT_OWNER_ID
        return AnalyticalTime("UTC" if saved else zone, 240)

    async def phone_days(session, *, owner_id, **kwargs):
        assert owner_id == owner
        return {"activity.steps": {_WATCH: {_DAY: 4000}}}

    monkeypatch.setattr(v2_metrics._SETTINGS, "get", settings)

    async def buckets(session, *, owner_id, start, **kwargs):
        assert not sole_phone
        assert owner_id == owner
        assert start == datetime(2026, 2, 22, tzinfo=ZoneInfo(zone))
        return [replace(_bucket(stream_id=_WATCH), phone_total=4000)]

    async def only_source(session, *, owner_id, stream_id, days, **kwargs):
        assert (owner_id, stream_id, days) == (owner, _WATCH, {_DAY})
        return _SOURCE if sole_phone else None

    monkeypatch.setattr(v2_metrics._DAILY, "query_phone_days", phone_days)
    monkeypatch.setattr(v2_metrics._DAILY, "sole_phone_source", only_source)
    monkeypatch.setattr(v2_metrics._DAILY, "query_daily_buckets", buckets)
    point = {"t": now.isoformat(), "aggregation_scope": "interval_component", "stream_id": _WATCH}
    item = {"metric": {"id": "activity.steps"}, "points": [point]}
    await v2_metrics._add_day_totals(None, [item], owner, now - timedelta(days=7), now, None)
    assert item["phone_today"] == _DAY.isoformat()
    assert item["day_totals"] == {
        _DAY.isoformat(): {
            "value": 4000,
            "stream_id": _WATCH,
            "source_id": _SOURCE,
            "aggregation_scope": "device_day_total",
        }
    }
    assert "phone_day" not in point
    assert zone not in str(item)


@pytest.mark.parametrize("scope", ["interval_component", "owner_all_source_day_total"])
@pytest.mark.asyncio
async def test_single_walks_get_one_total_per_date_from_midnight(monkeypatch, scope) -> None:
    """Two walks of 3,001 steps are 6,002 steps on that day, not two days of 3,001."""
    now = datetime(2026, 3, 1, 20, tzinfo=UTC)
    asked = []

    async def settings(session, *, owner_id):
        return AnalyticalTime("UTC", 240)

    async def no_phone(session, **kwargs):
        return {}

    async def buckets(session, *, metric_id, day_boundary_minutes, **kwargs):
        asked.append((metric_id, day_boundary_minutes))
        return [_bucket(stream_id=_WATCH, count=2, total=6002)]

    monkeypatch.setattr(v2_metrics._SETTINGS, "get", settings)
    monkeypatch.setattr(v2_metrics._DAILY, "query_phone_days", no_phone)
    monkeypatch.setattr(v2_metrics._DAILY, "query_daily_buckets", buckets)
    series = [
        {
            "metric": {"id": metric_id},
            "points": [
                {"t": f"2026-03-01T{hour}:00:00Z", "value": 3001, "aggregation_scope": scope}
                for hour in (10, 12)
            ],
        }
        for metric_id in ("activity.steps", "vital.heart_rate")
    ]
    start = now - timedelta(days=7)
    await v2_metrics._add_day_totals(None, series, UUID(_SOURCE), start, now, None)
    steps, heart = series
    assert "day_totals" not in heart
    if scope == "owner_all_source_day_total":
        assert "day_totals" not in steps and asked == []
        return
    assert asked == [("activity.steps", 0)]
    assert {day: total["value"] for day, total in steps["day_totals"].items()} == {
        _DAY.isoformat(): 6002
    }
    assert steps["phone_today"] == "2026-03-01"


def test_snapshot_beats_its_own_components_and_apple_wins_a_tie():
    phone = replace(_bucket(stream_id=_RING), phone_total=6500)
    apple = _bucket(stream_id=_WATCH, scope="owner_all_source_day_total", latest=6500)
    snapshot = _bucket(stream_id=_WATCH, scope="device_day_total", latest=4200)
    components = _bucket(stream_id=_WATCH, total=9000)
    day = _DAY.isoformat()
    totals = v2_metrics._day_totals([components, snapshot, phone], None)
    assert totals[day]["value"] == 6500
    assert v2_metrics._day_totals([components, snapshot], None)[day]["value"] == 4200
    for pair in ([apple, phone], [phone, apple]):
        assert v2_metrics._day_totals(pair, None)[day]["stream_id"] == _WATCH


@pytest.mark.asyncio
async def test_only_activity_totals_request_midnight_instead_of_the_saved_boundary(fake) -> None:
    repo = fake([], time_zone="Europe/Istanbul", boundary=240)
    regular = await v2_metrics.metric_daily("activity.steps", session=None)
    counted = await v2_metrics.metric_daily("activity.steps", session=None, activity_totals=True)
    measured = await v2_metrics.metric_daily("vital.heart_rate", session=None, activity_totals=True)
    assert [call["day_boundary_minutes"] for call in repo.calls] == [240, 0, 240]
    assert [body["day_boundary_minutes"] for body in (regular, counted, measured)] == [240, 0, 240]
    assert "day_totals" not in regular and "day_totals" not in measured
    assert counted["day_totals"] == {}
    assert datetime.fromisoformat(counted["start"]).hour == 0
