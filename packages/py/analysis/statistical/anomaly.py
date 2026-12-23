"""Anomaly detection - z-score deviation from a 30-day personal baseline.

Three metrics are checked:

* ``heart_rate`` - hourly aggregates over yesterday vs hourly
  distribution over the preceding 30 days. Uses ``hr_hourly`` with a raw
  ``heart_rate`` fallback that mirrors
  :class:`~analysis.statistical.aggregator.DataAggregator`.
* ``hrv`` - raw rows in the ``hrv`` hypertable, since Apple Watch only
  records ~5-30 HRV samples per day and no continuous aggregate exists.
* ``resting_heart_rate`` - the device's own value, one per day, from one
  device. A day's value carries the time the day starts, so an ad-hoc check
  looks one day further back for it; otherwise a phone that sends in the
  morning delivers yesterday's value after its 24 hours are over.

All go through the same z-score machinery: compute
``z = (x - baseline_mean) / baseline_stddev`` per observation in the
lookback window, flag anything with ``|z| >= threshold``. Threshold
scales with ``AnomalyConfig.sensitivity`` (low/normal/high). A metric is
judged only once its baseline holds 14 observations on 7 different days.

Context filtering runs after detection to suppress physiologically
explainable anomalies:

* HR spikes during a logged ``workouts`` row → drop.
* HR drops during the sleep window (23:00-07:00) → drop.
* HRV drops within 4h of a workout end → downgrade from
  watch/alert to info.

The detector never raises from SQL errors - the engine wraps its
call-site in best-effort logic so a missing ``hrv`` row or an empty
workouts table can't fail the daily briefing.

Statistical machinery and context filtering stay here; callers inject the
storage-backed observation/workout reads.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

from ..types import Anomaly, DataSummary, Sensitivity, Severity
from .baselines import compute_baseline
from .gates import check_sufficiency

log = logging.getLogger("healthsave.analysis")

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable
    from typing import Protocol

    ObservationFetcher = Callable[[datetime, datetime], Awaitable[list[tuple[datetime, float]]]]

    class AnomalyDataSource(Protocol):
        async def fetch_hr_observations(
            self, start: datetime, end: datetime
        ) -> list[tuple[datetime, float]]: ...

        async def fetch_hrv_observations(
            self, start: datetime, end: datetime
        ) -> list[tuple[datetime, float]]: ...

        async def fetch_resting_hr_observations(
            self, start: datetime, end: datetime
        ) -> list[tuple[datetime, float]]: ...

        async def fetch_workouts(
            self, start: datetime, end: datetime
        ) -> list[dict[str, datetime]]: ...


# Sensitivity → z-score floor (below this, nothing is flagged).
# `normal` is the literature-standard 2-sigma cutoff; `low` is the
# conservative "only wake me up for something dramatic" tier; `high`
# surfaces smaller deviations for power users watching a trend.
_SENSITIVITY_FLOOR: dict[Sensitivity, float] = {
    "low": 2.5,
    "normal": 2.0,
    "high": 1.5,
}

# Severity tier boundaries above the sensitivity floor.
_WATCH_Z = 2.5
_ALERT_Z = 3.0

# Context-filter windows (D6/D7 in the PRD).
_POST_WORKOUT_WINDOW = timedelta(hours=4)
_SLEEP_START_HOUR = 23
_SLEEP_END_HOUR = 7


def _severity_for(z: float, threshold: float) -> Severity | None:
    """Tier a z-score into ``info``/``watch``/``alert`` or suppress it.

    Below ``threshold`` → None (suppressed). Tier boundaries above the
    floor are fixed: ``[floor, _WATCH_Z) → info``, ``[_WATCH_Z, _ALERT_Z) → watch``,
    ``[_ALERT_Z, ∞) → alert``.
    """
    abs_z = abs(z)
    if abs_z < threshold:
        return None
    if abs_z < _WATCH_Z:
        return "info"
    if abs_z < _ALERT_Z:
        return "watch"
    return "alert"


class AnomalyDetector:
    """Detect statistically significant deviations from personal baseline."""

    def __init__(self, data_source: AnomalyDataSource, config) -> None:
        """Store collaborators.

        ``config`` is the full :class:`~analysis.config.AnalysisConfig`.
        We read ``config.analysis.anomaly_detection.sensitivity`` to pick
        the z-score floor and ``config.analysis.daily_briefing.baseline_days``
        for the rolling-baseline window length.
        """
        self.data_source = data_source
        self.config = config

    @property
    def _threshold(self) -> float:
        sensitivity = self.config.analysis.anomaly_detection.sensitivity
        return _SENSITIVITY_FLOOR.get(sensitivity, 2.0)

    @property
    def _baseline_days(self) -> int:
        return self.config.analysis.daily_briefing.baseline_days

    async def detect(
        self, lookback_days: int = 1, *, end_at: datetime | None = None
    ) -> list[Anomaly]:
        """Return anomalies detected in the ``lookback_days`` window.

        By default the window ends at ``now`` so ad-hoc checks can catch
        fresh post-sync data. Callers that need a completed calendar day
        (daily briefing) pass ``end_at`` set to midnight UTC. Baseline is
        the ``baseline_days`` immediately preceding the lookback window.
        An empty list is the correct result when there is no data, not
        an error - the engine differentiates "nothing detected" from
        "detector crashed" via exception propagation.
        """
        end = end_at or datetime.now(tz=UTC)
        start = end - timedelta(days=lookback_days)
        baseline_start = start - timedelta(days=self._baseline_days)
        threshold = self._threshold

        hr = await self._zscore_anomalies(
            metric="heart_rate",
            fetcher=self.data_source.fetch_hr_observations,
            window_start=start,
            window_end=end,
            baseline_start=baseline_start,
            threshold=threshold,
        )
        hrv = await self._zscore_anomalies(
            metric="hrv",
            fetcher=self.data_source.fetch_hrv_observations,
            window_start=start,
            window_end=end,
            baseline_start=baseline_start,
            threshold=threshold,
        )
        resting_start = start if end_at else start - timedelta(days=1)
        resting = await self._zscore_anomalies(
            metric="resting_heart_rate",
            fetcher=self.data_source.fetch_resting_hr_observations,
            window_start=resting_start,
            window_end=end,
            baseline_start=resting_start - timedelta(days=self._baseline_days),
            threshold=threshold,
        )
        raw = hr + hrv + resting
        if not raw:
            return []
        return await self._filter_context(raw)

    async def _zscore_anomalies(
        self,
        *,
        metric: str,
        fetcher: ObservationFetcher,
        window_start: datetime,
        window_end: datetime,
        baseline_start: datetime,
        threshold: float,
    ) -> list[Anomaly]:
        """Shared z-score loop for a single metric.

        ``fetcher`` is an async callable returning ``[(timestamp, value), ...]``
        for a given window; the metrics differ only in which storage adapter
        fetcher is injected, so the z-score machinery is identical.
        """
        observations = await fetcher(window_start, window_end)
        if not observations:
            return []

        baseline_samples = await fetcher(baseline_start, window_start)
        if not self._has_sufficient_baseline(baseline_samples):
            return []

        baseline = compute_baseline(baseline_samples)
        if baseline is None or baseline.stddev == 0:
            return []

        anomalies: list[Anomaly] = []
        for obs_time, value in observations:
            z = (value - baseline.mean) / baseline.stddev
            severity = _severity_for(z, threshold)
            if severity is None:
                continue
            anomalies.append(
                Anomaly(
                    metric=metric,
                    magnitude=z,
                    direction="up" if z > 0 else "down",
                    severity=severity,
                    detected_at=obs_time,
                    context={
                        "value": value,
                        "baseline_mean": baseline.mean,
                        "baseline_stddev": baseline.stddev,
                    },
                )
            )
        return anomalies

    # ──────────────────────────────────────────────────────────────
    #  Context filter
    # ──────────────────────────────────────────────────────────────

    async def _filter_context(self, anomalies: list[Anomaly]) -> list[Anomaly]:
        """Drop or downgrade anomalies with an obvious physiological cause.

        * HR spike during a logged workout → drop.
        * HR drop during sleep window (23:00-07:00) → drop.
        * HRV drop within 4h of a workout end → downgrade severity.
        """
        times = [a.detected_at for a in anomalies if a.detected_at is not None]
        if not times:
            return anomalies

        min_t = min(times) - _POST_WORKOUT_WINDOW
        max_t = max(times)
        workouts = await self.data_source.fetch_workouts(min_t, max_t)

        kept: list[Anomaly] = []
        for anomaly in anomalies:
            detected = anomaly.detected_at
            if detected is None:
                kept.append(anomaly)
                continue

            # Rule 1: HR-up during a workout → drop.
            if (
                anomaly.metric == "heart_rate"
                and anomaly.direction == "up"
                and any(w["start"] <= detected <= w["end"] for w in workouts)
            ):
                continue

            # Rule 2: HR-down during sleep window → drop.
            if (
                anomaly.metric == "heart_rate"
                and anomaly.direction == "down"
                and self._in_sleep_window(detected)
            ):
                continue

            # Rule 3: HRV-down within the post-workout window → downgrade.
            if anomaly.metric == "hrv" and anomaly.direction == "down":
                recent_workout = any(
                    w["end"] <= detected <= w["end"] + _POST_WORKOUT_WINDOW for w in workouts
                )
                if recent_workout and anomaly.severity in ("watch", "alert"):
                    # Record why we downgraded so the API/LLM can explain it.
                    downgrade_context = {
                        **anomaly.context,
                        "downgrade_reason": "post_workout",
                    }
                    anomaly = anomaly.model_copy(
                        update={"severity": "info", "context": downgrade_context}
                    )

            kept.append(anomaly)
        return kept

    # ──────────────────────────────────────────────────────────────
    #  Internals
    # ──────────────────────────────────────────────────────────────

    def _has_sufficient_baseline(self, samples: list[tuple[datetime, float]]) -> bool:
        """Enforce the Phase 2 data-sufficiency gate on the baseline."""
        summary = DataSummary(
            observation_count=len(samples),
            days_with_data=len({sample_time.date() for sample_time, _ in samples}),
        )
        return check_sufficiency("anomaly_detection", summary).is_sufficient

    @staticmethod
    def _in_sleep_window(when: datetime) -> bool:
        """True when ``when`` falls in the nightly sleep window."""
        hour = when.hour
        return hour >= _SLEEP_START_HOUR or hour < _SLEEP_END_HOUR
