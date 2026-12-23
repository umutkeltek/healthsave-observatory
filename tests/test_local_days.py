"""Every day the server works with is cut at the person's own midnight."""

from __future__ import annotations

import sys
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from analysis.config import AnalysisConfig  # noqa: E402
from analysis.engine import AnalysisEngine  # noqa: E402
from analysis.experiments import ExperimentRunner  # noqa: E402
from analysis.statistical import labs  # noqa: E402
from analysis.statistical.aggregator import DataAggregator  # noqa: E402
from analysis.statistical.anomaly import AnomalyDetector  # noqa: E402
from analysis.statistical.trends import TrendAnalyzer  # noqa: E402
from contracts.analytical_time import AnalyticalTime  # noqa: E402

ZONES = ("America/Los_Angeles", "Europe/Istanbul", "Asia/Kolkata")
HALF_DAY = timedelta(hours=12)


def _midnight(zone: str, day: date) -> datetime:
    return datetime(day.year, day.month, day.day, tzinfo=AnalyticalTime(zone, 0).zone)


def _saved(zone: str, boundary: int = 0):
    async def read() -> AnalyticalTime:
        return AnalyticalTime(zone, boundary)

    return read


class _Windows:
    def __init__(self) -> None:
        self.calls: list[tuple[str, datetime, datetime]] = []

    async def __call__(self, metric_id, start, end):
        self.calls.append((metric_id, start, end))
        return {"avg": 10.0, "min": 1.0, "max": 20.0, "count": 5}


@pytest.mark.asyncio
@pytest.mark.parametrize("zone", ZONES)
@pytest.mark.parametrize("clock", [(0, 30), (23, 30)])
async def test_yesterday_is_the_local_yesterday(zone: str, clock: tuple[int, int]) -> None:
    today = date(2026, 12, 23)
    now = _midnight(zone, today) + timedelta(hours=clock[0], minutes=clock[1])
    windows = _Windows()

    summary = await DataAggregator(windows, analytical_time=_saved(zone)).summarize_period(
        "daily", 1, metrics=["vital.heart_rate"], now=now.astimezone(UTC)
    )

    yesterday, baseline = windows.calls
    assert yesterday[1:] == (_midnight(zone, date(2026, 12, 22)), _midnight(zone, today))
    assert baseline[1:] == (
        _midnight(zone, date(2026, 11, 23)),
        _midnight(zone, date(2026, 12, 22)),
    )
    assert summary.period_end == _midnight(zone, today)


@pytest.mark.asyncio
@pytest.mark.parametrize("zone", ZONES)
async def test_yesterdays_day_total_is_the_one_the_phone_dated_yesterday(zone: str) -> None:
    now = (_midnight(zone, date(2026, 12, 23)) + timedelta(hours=6)).astimezone(UTC)
    windows = _Windows()
    aggregator = DataAggregator(windows, analytical_time=_saved(zone, 240))

    await aggregator.summarize_period("daily", 1, metrics=["activity.steps"], now=now)

    _, start, end = windows.calls[0]
    inside = [
        day
        for day in (date(2026, 12, 21), date(2026, 12, 22), date(2026, 12, 23))
        if start <= _midnight(zone, day) < end
    ]
    assert inside == [date(2026, 12, 22)]


@pytest.mark.asyncio
async def test_the_day_of_a_clock_change_is_read_whole() -> None:
    windows = _Windows()
    aggregator = DataAggregator(windows, analytical_time=_saved("America/Los_Angeles"))
    now = datetime(2026, 11, 2, 14, tzinfo=UTC)

    await aggregator.summarize_period("daily", 1, metrics=["vital.heart_rate"], now=now)

    _, start, end = windows.calls[0]
    assert end - start == timedelta(hours=25)


@pytest.mark.asyncio
@pytest.mark.parametrize("zone", ZONES)
async def test_a_trend_reads_whole_local_days(zone: str) -> None:
    calls = []

    async def fetch(metric, start, end, time_basis):
        calls.append((start, end, time_basis.time_zone))
        return []

    now = (_midnight(zone, date(2026, 12, 23)) + timedelta(minutes=30)).astimezone(UTC)
    analyzer = TrendAnalyzer(fetch, analytical_time=_saved(zone))
    await analyzer.analyze("heart_rate", days=30, now=now)

    assert calls == [
        (_midnight(zone, date(2026, 11, 23)), _midnight(zone, date(2026, 12, 23)), zone)
    ]


class _HeartRate:
    def __init__(self, reading: tuple[datetime, float]) -> None:
        self.reading = reading
        self.windows: list[tuple[datetime, datetime]] = []

    async def fetch_hr_observations(self, start, end):
        self.windows.append((start, end))
        if len(self.windows) == 1:
            return [self.reading]
        first = self.reading[0] - timedelta(days=31)
        return [(first + timedelta(days=i), 65.0 + (i % 3) * 0.5) for i in range(30)]

    async def fetch_hrv_observations(self, start, end):
        return []

    async def fetch_resting_hr_observations(self, start, end):
        return []

    async def fetch_workouts(self, start, end):
        return []


@pytest.mark.asyncio
@pytest.mark.parametrize("zone", ZONES)
async def test_a_low_heart_rate_at_night_is_sleep_and_at_noon_is_not(zone: str) -> None:
    async def flagged(hour: int, minute: int) -> int:
        at = _midnight(zone, date(2026, 12, 22)) + timedelta(hours=hour, minutes=minute)
        source = _HeartRate((at.astimezone(UTC), 40.0))
        detector = AnomalyDetector(source, AnalysisConfig(), analytical_time=_saved(zone))
        return len(await detector.detect(lookback_days=1))

    assert await flagged(0, 30) == 0
    assert await flagged(6, 30) == 0
    assert await flagged(12, 0) == 1
    assert await flagged(23, 30) == 0


def _frozen(monkeypatch, module, now: datetime) -> None:
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return now.astimezone(tz) if tz else now.replace(tzinfo=None)

    monkeypatch.setattr(module, "datetime", Clock)


class _Session:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def commit(self):
        return None


def _engine(monkeypatch, zone: str, boundary: int = 0) -> AnalysisEngine:
    config = AnalysisConfig()
    config.analysis.anomaly_detection.enabled = True
    engine = AnalysisEngine(_Session, None, config)

    async def saved(_session) -> AnalyticalTime:
        return AnalyticalTime(zone, boundary)

    monkeypatch.setattr(engine, "_analytical_time", saved)
    return engine


@pytest.mark.asyncio
@pytest.mark.parametrize("zone", ZONES)
async def test_the_briefing_looks_for_unusual_readings_in_the_local_yesterday(
    monkeypatch, zone: str
) -> None:
    import analysis.engine as engine_module

    now = _midnight(zone, date(2026, 12, 23)) + timedelta(hours=7)
    _frozen(monkeypatch, engine_module, now.astimezone(UTC))
    engine = _engine(monkeypatch, zone)
    source = _HeartRate((_midnight(zone, date(2026, 12, 22)) + HALF_DAY, 66.0))
    engine.anomaly_detector.data_source = source

    await engine._detect_anomalies_safely()

    assert source.windows[0] == (
        _midnight(zone, date(2026, 12, 22)),
        _midnight(zone, date(2026, 12, 23)),
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("zone", ZONES)
async def test_daily_series_never_hold_a_part_of_today(monkeypatch, zone: str) -> None:
    import analysis.engine as engine_module
    import storage.timescale.analysis as analysis_sql

    calls = {}

    async def fetch(session, metric_id, start, end, **kwargs):
        calls[metric_id] = (start, end)
        return []

    monkeypatch.setattr(analysis_sql, "fetch_metric_daily_series", fetch)
    # 02:00 with a day that starts at 04:00: yesterday is still running.
    now = _midnight(zone, date(2026, 12, 23)) + timedelta(hours=2)
    _frozen(monkeypatch, engine_module, now.astimezone(UTC))
    engine = _engine(monkeypatch, zone, 240)

    await engine._fetch_metric_daily_series("vital.heart_rate", days=30)
    await engine._fetch_metric_daily_series("activity.steps", days=30)

    assert calls["vital.heart_rate"] == (
        _midnight(zone, date(2026, 11, 22)) + timedelta(hours=4),
        _midnight(zone, date(2026, 12, 22)) + timedelta(hours=4),
    )
    start, end = calls["activity.steps"]
    assert start <= _midnight(zone, date(2026, 11, 22))
    assert _midnight(zone, date(2026, 12, 21)) < end <= _midnight(zone, date(2026, 12, 22))


@pytest.mark.asyncio
async def test_hourly_averages_are_not_used_where_days_start_on_a_half_hour(monkeypatch) -> None:
    import storage.timescale.analysis as analysis_sql

    used = []

    async def hourly(session, start, end, **kwargs):
        used.append(("hourly", kwargs))
        return [SimpleNamespace(day=date(2026, 12, 1), value=60.0)]

    async def raw(session, start, end, **kwargs):
        used.append(("raw", kwargs))
        return [SimpleNamespace(day=date(2026, 12, 1), value=61.0)]

    monkeypatch.setattr(analysis_sql, "fetch_heart_rate_daily_from_hourly", hourly)
    monkeypatch.setattr(analysis_sql, "fetch_heart_rate_daily_from_raw", raw)
    engine = AnalysisEngine(_Session, None, AnalysisConfig())

    for zone, boundary in (("Europe/Istanbul", 0), ("Asia/Kolkata", 0), ("Europe/Istanbul", 270)):
        basis = AnalyticalTime(zone, boundary)
        await engine._fetch_trend_daily_values(
            "heart_rate",
            _midnight(zone, date(2026, 11, 23)),
            _midnight(zone, date(2026, 12, 23)),
            basis,
        )

    assert [name for name, _ in used] == ["hourly", "raw", "raw"]
    assert used[0][1] == {"time_zone": "Europe/Istanbul", "day_boundary_minutes": 0}


class _Readings:
    def __init__(self, zone: str) -> None:
        self.zone = zone
        self.windows: dict[str, tuple[datetime, datetime]] = {}

    async def query_series(self, session, *, metric_id, start, end, **kwargs):
        self.windows[metric_id] = (start, end)
        return []


class _NoResults:
    async def insert_result(self, session, **kwargs):
        return SimpleNamespace(**kwargs)


@pytest.mark.asyncio
@pytest.mark.parametrize("zone", ZONES)
async def test_an_experiment_reads_its_own_local_days(zone: str) -> None:
    readings = _Readings(zone)
    runner = ExperimentRunner(
        _Session,
        time_series=readings,
        experiment_repository=_NoResults(),
        analytical_time=AnalyticalTime(zone, 0),
    )
    experiment = SimpleNamespace(
        id=UUID("11111111-1111-1111-1111-111111111111"),
        lever_metric_id="activity.steps",
        outcome_metric_id="vital.heart_rate",
        design="ABAB",
        block_days=3,
        start_date=date(2026, 12, 1),
        status="collecting",
    )

    await runner.run_controlled(experiment, as_of=date(2026, 12, 5), persist=False)

    assert readings.windows["vital.heart_rate"] == (
        _midnight(zone, date(2026, 12, 1)),
        _midnight(zone, date(2026, 12, 6)),
    )
    start, end = readings.windows["activity.steps"]
    dates = [date(2026, 11, 30) + timedelta(days=i) for i in range(8)]
    inside = [day for day in dates if start <= _midnight(zone, day) < end]
    assert inside == [date(2026, 12, 1) + timedelta(days=i) for i in range(5)]


@pytest.mark.asyncio
@pytest.mark.parametrize("zone", ZONES)
async def test_an_experiment_keeps_a_day_total_on_its_date(zone: str) -> None:
    class Totals:
        async def query_series(self, session, **kwargs):
            return [SimpleNamespace(t=_midnight(zone, date(2026, 12, 3)), value=8000.0)]

    runner = ExperimentRunner(_Session, time_series=Totals(), experiment_repository=_NoResults())
    days = (date(2026, 12, 1), date(2026, 12, 9))
    basis = AnalyticalTime(zone, 240)

    totals = await runner._series(None, "activity.steps", *days, basis)
    readings = await runner._series(None, "vital.heart_rate", *days, basis)

    assert list(totals) == [date(2026, 12, 3)]
    assert list(readings) == [date(2026, 12, 2)]


@pytest.mark.parametrize("zone", ZONES)
def test_a_lab_window_counts_local_days(zone: str) -> None:
    draw = labs.LabPoint(
        specimen_at=_midnight(zone, date(2026, 12, 10)),
        value=1.0,
        unit="ng/mL",
        stream_id="lab",
        lab="lab",
    )
    day = _midnight(zone, date(2026, 12, 5))
    samples = [
        labs.WearableSample(day + timedelta(minutes=30), 60.0, date(2026, 12, 5)),
        labs.WearableSample(day + timedelta(hours=23, minutes=30), 62.0, date(2026, 12, 5)),
    ]
    assert labs._window(draw, samples).days_with_data == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("zone", ZONES)
@pytest.mark.parametrize("boundary", [0, 4 * 60])
async def test_a_briefing_judges_yesterdays_resting_heart_rate(zone: str, boundary: int) -> None:
    today = date(2026, 12, 23)
    values = {today - timedelta(days=back): 58.0 + back % 3 for back in range(40)}
    values[today - timedelta(days=1)] = 80.0
    values[today] = 90.0

    class Resting(_HeartRate):
        async def fetch_hr_observations(self, start, end):
            return []

        async def fetch_resting_hr_observations(self, start, end):
            stamped = ((_midnight(zone, day), value) for day, value in sorted(values.items()))
            return [(at, value) for at, value in stamped if start <= at < end]

    end = _midnight(zone, today) + timedelta(minutes=boundary)
    source = Resting((end, 0.0))
    detector = AnomalyDetector(source, AnalysisConfig(), analytical_time=_saved(zone, boundary))

    found = await detector.detect(lookback_days=1, end_at=end.astimezone(UTC))

    assert [a.context["value"] for a in found] == [80.0]


@pytest.mark.asyncio
@pytest.mark.parametrize("zone", ZONES)
async def test_an_experiment_keeps_a_watchs_daily_value_on_its_date(zone: str) -> None:
    windows = {}

    class Watch:
        async def query_series(self, session, *, metric_id, start, end, **kwargs):
            windows[metric_id] = (start, end)
            return [SimpleNamespace(t=_midnight(zone, date(2026, 12, 3)), value=52.0)]

    runner = ExperimentRunner(_Session, time_series=Watch(), experiment_repository=_NoResults())
    days = (date(2026, 12, 1), date(2026, 12, 4))
    basis = AnalyticalTime(zone, 240)

    for metric_id in ("vital.resting_heart_rate", "vital.walking_heart_rate_average"):
        assert await runner._series(None, metric_id, *days, basis) == {date(2026, 12, 3): 52.0}
        assert windows[metric_id] == (_midnight(zone, days[0]), _midnight(zone, days[1]))


@pytest.mark.asyncio
@pytest.mark.parametrize("zone", ZONES)
async def test_the_briefing_reads_yesterdays_resting_heart_rate(zone: str) -> None:
    now = (_midnight(zone, date(2026, 12, 23)) + timedelta(hours=6)).astimezone(UTC)
    windows = _Windows()
    aggregator = DataAggregator(windows, analytical_time=_saved(zone, 240))

    await aggregator.summarize_period("daily", 1, metrics=["vital.resting_heart_rate"], now=now)

    assert windows.calls[0][1:] == (
        _midnight(zone, date(2026, 12, 22)),
        _midnight(zone, date(2026, 12, 23)),
    )
