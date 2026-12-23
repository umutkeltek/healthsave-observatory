"""Analysis engine - orchestrator for statistical + LLM runs.

Phase 2 activation: ``run_daily_briefing`` now also runs the anomaly
detector, persists each anomaly as an ``analysis_findings`` row, and
feeds a formatted anomaly bullet list into the prompt. A lightweight
sibling, ``run_anomaly_check``, runs the same detector on a 30-minute
cron without touching the LLM. Phase 2b adds trend analysis as another
structured Brain-1-only run, plus weekly summaries
(``run_weekly_summary``) and cross-metric correlation analysis
(``run_correlation_analysis``) as scheduled runs.

Phase 5F lifted every SQL statement out of this module into
``storage.timescale.analysis``. The orchestrator below now composes
those storage helpers with the LLM client and the statistical
collaborators (aggregator / anomaly / trend). No ``import sqlalchemy``
remains here — the storage zone invariant
(``tests/contract/test_storage_invariant.py``) is what enforces it.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Awaitable, Callable
from contextlib import asynccontextmanager
from datetime import UTC, date, datetime, timedelta
from typing import Any, TypeVar

from contracts.analytical_time import AnalyticalTime, analytical_day, analytical_day_bounds

from .change_phrasing import percent_change_phrase
from .llm.client import HealthLLMClient
from .llm.prompts.daily_briefing import DAILY_BRIEFING_PROMPT_TEMPLATE
from .llm.prompts.weekly_summary import WEEKLY_SUMMARY_PROMPT_TEMPLATE
from .statistical.aggregator import DataAggregator
from .statistical.anomaly import AnomalyDetector
from .statistical.correlations import CorrelationAnalyzer
from .statistical.finding_cards import (
    build_card,
    metric_name,
    metric_unit,
    moved_phrase,
    period_phrase,
    reading_and_usual_range,
)
from .statistical.metric_days import metric_window
from .statistical.recovery import RECOVERY_INPUT_METRICS, recovery_finding_data
from .statistical.trends import TrendAnalyzer
from .types import Anomaly, Finding, Insight


def _sql():
    """Lazy import handle for ``storage.timescale.analysis``.

    Eager `from storage.timescale import analysis` re-introduces the
    same circular-import that bit Phase 5C/5E:

      analysis.engine
        → storage.timescale.__init__ (imports `measurements`)
          → server.ingestion.mappers (triggers server.__init__)
            → server.ingestion.handlers shim
              → storage.timescale.measurements (still loading) — boom

    Tests that import analysis.engine without first importing server
    (e.g. test_analysis_engine.py) trip the cycle. Lazy-import keeps
    the storage hop deferred until the first DB call, by which point
    server has been pre-loaded by the FastAPI app or earlier test
    fixtures. Mirrors the pattern in storage/timescale/ingest.py.
    """
    from storage.timescale import analysis as analysis_sql

    return analysis_sql


def _briefings():
    """Lazy handle for ``storage.timescale.briefings`` (same cycle-avoidance as ``_sql``)."""
    from storage.timescale import briefings

    return briefings


log = logging.getLogger("healthsave.analysis")

_TREND_METRICS = ("heart_rate", "hrv")
_T = TypeVar("_T")


class _TimescaleAnomalyDataSource:
    """Timescale-backed read adapter injected into :class:`AnomalyDetector`."""

    def __init__(self, session_factory) -> None:
        self._session_factory = session_factory

    async def fetch_hr_observations(
        self, start: datetime, end: datetime
    ) -> list[tuple[datetime, float]]:
        async with self._session_factory() as session:
            return await _sql().fetch_hr_observations(session, start, end)

    async def fetch_hrv_observations(
        self, start: datetime, end: datetime
    ) -> list[tuple[datetime, float]]:
        async with self._session_factory() as session:
            return await _sql().fetch_hrv_observations(session, start, end)

    async def fetch_resting_hr_observations(
        self, start: datetime, end: datetime
    ) -> list[tuple[datetime, float]]:
        async with self._session_factory() as session:
            return await _sql().fetch_resting_hr_observations(session, start, end)

    async def fetch_workouts(self, start: datetime, end: datetime) -> list[dict[str, datetime]]:
        async with self._session_factory() as session:
            return await _sql().fetch_workouts(session, start, end)


class AnalysisEngine:
    """Top-level orchestrator.

    Composes the Brain-1 statistical pipeline (aggregator → anomaly /
    trend / correlation / scoring) with the Brain-2 LLM narrator into
    analysis runs. Phase 2 wires daily-briefing + anomaly-check
    end-to-end; the rest arrive in Phase 2b.
    """

    def __init__(self, session_factory, llm_client, config) -> None:
        """Store collaborators. The aggregator is owned by the engine."""
        self.session_factory = session_factory
        self.config = config
        self.llm_client = llm_client
        self.aggregator = DataAggregator(
            self._summarize_metric_window, analytical_time=self._saved_time
        )
        self.anomaly_detector = AnomalyDetector(
            _TimescaleAnomalyDataSource(session_factory), config, analytical_time=self._saved_time
        )
        self.trend_analyzer = TrendAnalyzer(
            self._fetch_trend_daily_values, analytical_time=self._saved_time
        )
        self.correlation_analyzer = CorrelationAnalyzer(self._fetch_metric_daily_series)

    async def _record_failover_audit(self, session, insight_result) -> None:
        """Persist narrator failovers as a ``narrator_failover`` audit event.

        Best-effort: the brief already succeeded on a fallback; a missing
        audit table (pre-migration-017 DB) or a write hiccup must not fail
        the run. But it must not be *silent* either — log at warning.
        The write runs in a savepoint: on PostgreSQL a failed INSERT aborts
        the transaction, and catching the error alone would leave the brief's
        later writes failing.
        Metadata carries candidate labels + short error strings only (the
        :class:`~analysis.llm.client.FailoverAttempt` contract) — never
        keys, prompts, or health data.
        """
        if not insight_result.failovers:
            return
        from storage.timescale.intelligence import default_repository as intelligence_repo

        try:
            await intelligence_repo.record_audit_isolated(
                session,
                event_type="narrator_failover",
                actor="analysis-engine",
                metadata={
                    "insight_type": insight_result.insight_type,
                    "served_by": insight_result.model,
                    "failed_candidates": [
                        {"candidate": a.candidate, "error": a.error}
                        for a in insight_result.failovers
                    ],
                },
            )
        except Exception:
            log.warning(
                "narrator failover audit write failed (run unaffected); "
                "served_by=%s after %d failed candidate(s)",
                insight_result.model,
                len(insight_result.failovers),
                exc_info=True,
            )

    async def _narrate(self, session, prompt: str, *, insight_type: str):
        """Narrate ``prompt`` via the per-owner *effective* LLM config.

        Phase 2b: each job re-resolves the narrator config from the DB
        (``analysis.intelligence.resolve_llm_config``) so a UI edit applies
        without a redeploy. When the owner is unconfigured / mode=off / the read
        fails, the resolver returns the startup (env) config unchanged and we
        reuse the prebuilt ``self.llm_client`` — identical to pre-2b behaviour.
        Otherwise a fresh client is built for this job from the DB config
        (construction is pure + cheap; litellm import stays deferred).
        """
        from .intelligence import resolve_llm_config

        effective = await resolve_llm_config(session, base=self.config.llm)
        client = self.llm_client if effective is self.config.llm else HealthLLMClient(effective)
        return await client.generate_insight(prompt, insight_type=insight_type)

    async def run_daily_briefing(self, *, skip_if_busy: bool = False) -> int | None:
        return await self._run_job_with_metrics(
            "daily_briefing", lambda: self._run_daily_briefing_impl(skip_if_busy=skip_if_busy)
        )

    async def _run_daily_briefing_impl(self, *, skip_if_busy: bool = False) -> int | None:
        """Produce yesterday's narrative morning briefing.

        Returns the newly-created ``analysis_runs.id`` on a completed run,
        or ``None`` when the run was skipped (no data in the lookback
        window). Skipped runs still persist a row in ``analysis_runs``
        for audit; callers that need that id can join via the
        completed_at timestamp. Also ``None``, with no row, while another
        daily briefing is in progress (:meth:`_lock_run_type`). Re-raises
        on failure after marking the run ``failed`` with an error message.
        """
        async with self.session_factory() as session:
            if not await self._lock_run_type(session, "daily_briefing", skip_if_busy=skip_if_busy):
                return None
            async with self._run_context(session, "daily_briefing") as run_id:
                summary = await self.aggregator.summarize_period(period="daily", days=1)

                if not summary.metrics:
                    await _sql().mark_run_skipped(session, run_id)
                    await session.commit()
                    return None

                finding_ids: list[int] = []
                for metric, metric_summary in summary.metrics.items():
                    summary_finding_id = await self._insert_finding(
                        session,
                        run_id=run_id,
                        finding=Finding(
                            finding_type="summary",
                            metric=metric,
                            severity="info",
                            structured_data=metric_summary,
                        ),
                    )
                    if summary_finding_id is not None:
                        finding_ids.append(summary_finding_id)

                anomalies = await self._detect_anomalies_safely()
                for anomaly in anomalies:
                    anomaly_finding_id = await self._insert_finding(
                        session,
                        run_id=run_id,
                        finding=Finding(
                            finding_type="anomaly",
                            metric=anomaly.metric,
                            severity=anomaly.severity,
                            structured_data=anomaly.model_dump(mode="json"),
                        ),
                    )
                    if anomaly_finding_id is not None:
                        finding_ids.append(anomaly_finding_id)

                recent_trends = await self._fetch_recent_findings(session, "trend")
                recent_correlations = await self._fetch_recent_findings(session, "correlation")

                prompt = DAILY_BRIEFING_PROMPT_TEMPLATE.format(
                    period_summary=_format_period_summary(summary.metrics),
                    anomalies=_format_anomalies_for_prompt(anomalies),
                    trends=_format_trends_for_prompt(recent_trends),
                    correlations=_format_correlations_for_prompt(recent_correlations),
                    days_of_data=_daily_data_days(summary.metrics),
                    minimum_required=1,
                )

                insight_result = await self._narrate(session, prompt, insight_type="daily_briefing")
                await self._record_failover_audit(session, insight_result)

                insight = Insight(
                    insight_type="daily_briefing",
                    narrative=insight_result.narrative,
                    findings_used=finding_ids,
                )

                await self._insert_insight(session, insight=insight, run_id=run_id)

                await _sql().mark_run_completed(
                    session,
                    run_id,
                    llm_provider=insight_result.model,
                    llm_tokens_in=insight_result.tokens_in,
                    llm_tokens_out=insight_result.tokens_out,
                )
                await session.commit()
                return run_id

    async def run_anomaly_check(self, *, skip_if_busy: bool = True) -> int | None:
        return await self._run_job_with_metrics(
            "anomaly_check", lambda: self._run_anomaly_check_impl(skip_if_busy=skip_if_busy)
        )

    async def _run_anomaly_check_impl(self, *, skip_if_busy: bool = True) -> int | None:
        """Lightweight detector run with no LLM narration.

        Persists an ``analysis_runs`` row with ``run_type='anomaly_check'``
        and writes each detected anomaly as an ``analysis_findings`` row.
        Returns the run id on completion, or ``None`` when the run was
        skipped because the detector found nothing, or with no row when a
        recent check makes this one redundant (cooldown) or another check
        is in progress (:meth:`_lock_run_type`).
        """
        async with self.session_factory() as session:
            # Lock first: once it is ours, any earlier check has committed,
            # so the cooldown read and the existing-anomaly filter see it.
            if not await self._lock_run_type(session, "anomaly_check", skip_if_busy=skip_if_busy):
                return None
            cooldown_minutes = self.config.analysis.anomaly_detection.cooldown_minutes
            if await _sql().within_cooldown(session, "anomaly_check", cooldown_minutes):
                return None

            async with self._run_context(session, "anomaly_check") as run_id:
                anomalies = await self.anomaly_detector.detect(lookback_days=1)
                anomalies = await self._filter_existing_anomalies(session, anomalies)

                if not anomalies:
                    await _sql().mark_run_skipped(session, run_id)
                    await session.commit()
                    return None

                for anomaly in anomalies:
                    await self._insert_finding(
                        session,
                        run_id=run_id,
                        finding=Finding(
                            finding_type="anomaly",
                            metric=anomaly.metric,
                            severity=anomaly.severity,
                            structured_data=anomaly.model_dump(mode="json"),
                        ),
                    )

                await _sql().mark_run_completed(session, run_id)
                await session.commit()
                return run_id

    async def run_weekly_summary(self, *, skip_if_busy: bool = False) -> int | None:
        return await self._run_job_with_metrics(
            "weekly_summary", lambda: self._run_weekly_summary_impl(skip_if_busy=skip_if_busy)
        )

    async def _run_weekly_summary_impl(self, *, skip_if_busy: bool = False) -> int | None:
        """Produce the weekly rollup narrative.

        Mirrors the daily briefing over a config-driven multi-day window:
        aggregate the week, persist summary findings, fold in the latest
        trends/correlations, narrate, and persist a ``weekly_summary`` insight.
        Returns the ``analysis_runs.id`` on completion, or ``None`` when the
        week had no data (skipped, no LLM call) or, with no row, while
        another weekly summary is in progress (:meth:`_lock_run_type`).
        """
        lookback_days = self.config.analysis.weekly_summary.lookback_days
        async with self.session_factory() as session:
            if not await self._lock_run_type(session, "weekly_summary", skip_if_busy=skip_if_busy):
                return None
            async with self._run_context(session, "weekly_summary") as run_id:
                summary = await self.aggregator.summarize_period(
                    period="weekly", days=lookback_days
                )

                if not summary.metrics:
                    await _sql().mark_run_skipped(session, run_id)
                    await session.commit()
                    return None

                finding_ids: list[int] = []
                for metric, metric_summary in summary.metrics.items():
                    finding_id = await self._insert_finding(
                        session,
                        run_id=run_id,
                        finding=Finding(
                            finding_type="summary",
                            metric=metric,
                            severity="info",
                            structured_data=metric_summary,
                        ),
                    )
                    if finding_id is not None:
                        finding_ids.append(finding_id)

                recent_trends = await self._fetch_recent_findings(session, "trend")
                recent_correlations = await self._fetch_recent_findings(session, "correlation")

                cards = _finding_cards_for_brief(
                    summary.metrics, recent_trends, recent_correlations
                )

                prompt = WEEKLY_SUMMARY_PROMPT_TEMPLATE.format(
                    period_summary=_format_period_summary(summary.metrics),
                    week_comparison=_format_week_comparison(summary.metrics),
                    trends=_format_trends_for_prompt(recent_trends),
                    correlations=_format_correlations_for_prompt(recent_correlations),
                    findings=_format_finding_cards_for_prompt(cards),
                    # The aggregator does not expose distinct-day counts; like the
                    # daily briefing this reports "data present for the period".
                    days_of_data=_daily_data_days(summary.metrics),
                    minimum_required=1,
                )

                insight_result = await self._narrate(session, prompt, insight_type="weekly_summary")
                await self._record_failover_audit(session, insight_result)

                await self._insert_insight(
                    session,
                    insight=Insight(
                        insight_type="weekly_summary",
                        narrative=insight_result.narrative,
                        findings_used=finding_ids,
                    ),
                    run_id=run_id,
                )

                await _sql().mark_run_completed(
                    session,
                    run_id,
                    llm_provider=insight_result.model,
                    llm_tokens_in=insight_result.tokens_in,
                    llm_tokens_out=insight_result.tokens_out,
                )
                await session.commit()
                return run_id

    async def run_trend_analysis(self, *, skip_if_busy: bool = False) -> list[Finding]:
        return await self._run_job_with_metrics(
            "trend_analysis", lambda: self._run_trend_analysis_impl(skip_if_busy=skip_if_busy)
        )

    async def _run_trend_analysis_impl(self, *, skip_if_busy: bool = False) -> list[Finding]:
        """Compute trend findings across enabled metrics.

        ``[]`` when no metric has a trend, or, with no run row, while another
        trend analysis is in progress (:meth:`_lock_run_type`).
        """
        async with self.session_factory() as session:
            if not await self._lock_run_type(session, "trend_analysis", skip_if_busy=skip_if_busy):
                return []
            async with self._run_context(session, "trend_analysis") as run_id:
                trends = []
                period_days = self.config.analysis.trend_analysis.period_days
                for metric in _TREND_METRICS:
                    trend = await self.trend_analyzer.analyze(metric, days=period_days)
                    if trend is not None:
                        trends.append(trend)

                if not trends:
                    await _sql().mark_run_skipped(session, run_id)
                    await session.commit()
                    return []

                findings: list[Finding] = []
                for trend in trends:
                    finding = Finding(
                        finding_type="trend",
                        metric=trend.metric,
                        severity="info",
                        structured_data=trend.model_dump(mode="json"),
                    )
                    await self._insert_finding(session, run_id=run_id, finding=finding)
                    findings.append(finding)

                await _sql().mark_run_completed(session, run_id)
                await session.commit()
                return findings

    async def run_correlation_analysis(self, *, skip_if_busy: bool = False) -> list[Finding]:
        return await self._run_job_with_metrics(
            "correlation_analysis",
            lambda: self._run_correlation_analysis_impl(skip_if_busy=skip_if_busy),
        )

    async def _run_correlation_analysis_impl(self, *, skip_if_busy: bool = False) -> list[Finding]:
        """Persist Spearman correlations for the configured metric pairs.

        Brain-1-only (no LLM): each significant, non-trivial correlation
        becomes a ``correlation`` finding, strongest-first — the order is the
        candidate ranking for an eventual n-of-1 experiment. No correlations
        (insufficient/misaligned data, or nothing meaningful) → skipped run.
        ``[]`` with no run row while another correlation analysis is in
        progress (:meth:`_lock_run_type`).
        """
        async with self.session_factory() as session:
            if not await self._lock_run_type(
                session, "correlation_analysis", skip_if_busy=skip_if_busy
            ):
                return []
            async with self._run_context(session, "correlation_analysis") as run_id:
                period_days = self.config.analysis.correlation_analysis.period_days
                correlations = await self.correlation_analyzer.analyze(days=period_days)

                if not correlations:
                    await _sql().mark_run_skipped(session, run_id)
                    await session.commit()
                    return []

                findings: list[Finding] = []
                for correlation in correlations:
                    finding = Finding(
                        finding_type="correlation",
                        metric=f"{correlation.metric_a}~{correlation.metric_b}",
                        severity="info",
                        structured_data=correlation.model_dump(mode="json"),
                    )
                    await self._insert_finding(session, run_id=run_id, finding=finding)
                    findings.append(finding)

                await _sql().mark_run_completed(session, run_id)
                await session.commit()
                return findings

    async def run_recovery_check(self, *, skip_if_busy: bool = False) -> int | None:
        return await self._run_job_with_metrics(
            "recovery_check", lambda: self._run_recovery_check_impl(skip_if_busy=skip_if_busy)
        )

    async def _run_recovery_check_impl(self, *, skip_if_busy: bool = False) -> int | None:
        """Compute today's Recovery Score and persist it as a single finding.

        Brain-1 only: summarizes the recovery-input metrics over the daily window
        and maps them through the open composite (``statistical.recovery`` →
        ``statistical.scoring``). No LLM. Persists one ``recovery_score`` finding
        — the shape the v2 read API and the web hero already consume
        (``structured_data.score``). Returns the run id on completion, or
        ``None`` when no real recovery signal was present: the run is marked
        skipped rather than emitting a fabricated score. Also ``None``, with
        no row, while another recovery check is in progress
        (:meth:`_lock_run_type`).
        """
        async with self.session_factory() as session:
            if not await self._lock_run_type(session, "recovery_check", skip_if_busy=skip_if_busy):
                return None
            async with self._run_context(session, "recovery_check") as run_id:
                summary = await self.aggregator.summarize_period(
                    period="daily", days=1, metrics=RECOVERY_INPUT_METRICS
                )
                data = recovery_finding_data(summary.metrics)
                if data is None:
                    await _sql().mark_run_skipped(session, run_id)
                    await session.commit()
                    return None

                await self._insert_finding(
                    session,
                    run_id=run_id,
                    finding=Finding(
                        finding_type="recovery_score",
                        metric="recovery",
                        severity="info",
                        structured_data=data,
                    ),
                )
                await _sql().mark_run_completed(session, run_id)
                await session.commit()
                return run_id

    async def _analytical_time(self, session) -> AnalyticalTime:
        from storage.timescale.observatory_settings import saved_analytical_time

        return await saved_analytical_time(session)

    async def _saved_time(self) -> AnalyticalTime:
        async with self.session_factory() as session:
            return await self._analytical_time(session)

    async def _fetch_metric_daily_series(self, metric_id: str, days: int) -> dict[date, float]:
        """Daily-series fetcher injected into :class:`CorrelationAnalyzer`.

        Reads the canonical store (via the storage zone) for ``metric_id`` over
        the trailing ``days`` window and returns a ``{day: mean_value}`` map.
        Opens its own session per metric, mirroring how the trend analyzer
        self-manages reads.
        """
        async with self.session_factory() as session:
            time_basis = await self._analytical_time(session)
            today = analytical_day(datetime.now(tz=UTC), time_basis)
            start, end = metric_window(metric_id, today - timedelta(days=days), today, time_basis)
            rows = await _sql().fetch_metric_daily_series(
                session,
                metric_id,
                start,
                end,
                time_zone=time_basis.time_zone,
                day_boundary_minutes=time_basis.day_boundary_minutes,
            )
        return {
            row.day: float(row.value)
            for row in rows
            if getattr(row, "value", None) is not None and getattr(row, "day", None) is not None
        }

    async def _summarize_metric_window(
        self, metric_id: str, start: datetime, end: datetime
    ) -> dict[str, Any]:
        """Metric-window fetcher injected into :class:`DataAggregator`."""
        async with self.session_factory() as session:
            return await _sql().summarize_metric_window(session, metric_id, start, end)

    async def _fetch_trend_daily_values(
        self, metric: str, start: datetime, end: datetime, time_basis: AnalyticalTime
    ) -> list[Any]:
        """Daily-value fetcher injected into :class:`TrendAnalyzer`."""
        days = {
            "time_zone": time_basis.time_zone,
            "day_boundary_minutes": time_basis.day_boundary_minutes,
        }
        async with self.session_factory() as session:
            if metric == "heart_rate":
                if _days_start_on_whole_hours(start, end, time_basis):
                    rows = await _sql().fetch_heart_rate_daily_from_hourly(
                        session, start, end, **days
                    )
                    if rows:
                        return rows
                return await _sql().fetch_heart_rate_daily_from_raw(session, start, end, **days)
            return await _sql().fetch_hrv_daily(session, start, end, **days)

    # ──────────────────────────────────────────────────────────────
    #  Internals
    # ──────────────────────────────────────────────────────────────

    async def _run_job_with_metrics(self, job: str, runner: Callable[[], Awaitable[_T]]) -> _T:
        # Lazy import keeps analysis usable when prometheus_client is absent.
        from observability.metrics import AI_BRIEFING_RUNS

        try:
            result = await runner()
        except Exception:
            AI_BRIEFING_RUNS.labels(job=job, result="failure").inc()
            raise

        AI_BRIEFING_RUNS.labels(job=job, result="success").inc()
        return result

    async def _lock_run_type(self, session, run_type: str, *, skip_if_busy: bool) -> bool:
        """Let one ``run_type`` run at a time, across processes.

        The worker's cron, the API's trigger routes and the anomaly check
        each ingest batch schedules can start the same run type at once.
        A run's 'running' row and findings stay invisible to other sessions
        until it commits, so neither the cooldown nor the existing-anomaly
        filter could see a run in progress, and overlapping runs wrote the
        same findings twice. This takes a transaction-scoped advisory lock
        on ``session``: call it first, before :meth:`_run_context`, so the
        lock lives exactly as long as the transaction that writes the run
        (commit, rollback or session close all release it).

        ``skip_if_busy`` (scheduled jobs, the per-batch anomaly check): when
        another run of this type holds the lock, return False at once; the
        caller returns its ordinary "skipped" value (``None`` or ``[]``)
        without a run row, so a background task never queues behind a long
        LLM run. Otherwise (a trigger route, which a person is waiting on):
        wait for that run to commit, then run, so the route answers as it
        did before the lock existed. Always True in that case.
        """
        if not skip_if_busy:
            await _sql().wait_for_run_type_lock(session, run_type)
            return True
        if await _sql().try_lock_run_type(session, run_type):
            return True
        log.info("%s skipped: another %s run is in progress", run_type, run_type)
        return False

    @asynccontextmanager
    async def _run_context(self, session, run_type: str):
        """Lifecycle wrapper for an ``analysis_runs`` row.

        Take :meth:`_lock_run_type` on the same session first. Yields the
        new ``run_id``. On exception inside the block, marks
        the run ``failed`` (best-effort) and re-raises the ORIGINAL
        exception - callers want the root cause, not a bookkeeping
        error that masks it.
        """
        started_at = datetime.now(tz=UTC)
        run_id = await _sql().begin_run(session, run_type)
        try:
            yield run_id
        except Exception as exc:
            await self._mark_run_failed(
                session, run_id, exc, run_type=run_type, started_at=started_at
            )
            raise

    async def _mark_run_failed(
        self,
        session,
        run_id: int | None,
        exc: Exception,
        *,
        run_type: str,
        started_at: datetime,
    ) -> None:
        """Best-effort: leave a ``status='failed'`` row for the run. Swallows
        secondary errors so the ORIGINAL exception from the caller is what
        propagates.

        The UPDATE runs in the run's own transaction and commits what the
        run wrote so far. When that transaction is unusable (a database
        error aborted it, and PostgreSQL refuses every statement until
        rollback), roll back and write the run again as failed on its own.
        """
        if run_id is None:
            return
        try:
            await _sql().mark_run_failed(session, run_id, str(exc))
            return
        except Exception:
            log.warning(
                "analysis_runs.id=%s: could not mark failed in its transaction; "
                "rolling back and recording it again",
                run_id,
                exc_info=True,
            )
        try:
            await session.rollback()
            await _sql().record_failed_run(
                session,
                run_id=run_id,
                run_type=run_type,
                started_at=started_at,
                error_message=str(exc),
            )
        except Exception:
            log.exception("failed to mark analysis_runs.id=%s as failed", run_id)

    async def _insert_finding(self, session, *, run_id: int | None, finding: Finding) -> int | None:
        """Persist one finding via the storage helper and return its id.

        Also builds the finding's :class:`~contracts.findings.FindingCard`
        deterministically (Brain-1, pure) and persists it alongside the raw
        ``structured_data``. A finding the builder can't describe honestly
        (unknown type / too thin) persists with a ``NULL`` card and is served as
        ``schema_version 0`` — never a fabricated card.
        """
        card = build_card(
            finding.finding_type,
            finding.metric,
            finding.structured_data,
            finding.severity,
        )
        return await _sql().insert_finding(
            session,
            run_id=run_id,
            finding_type=finding.finding_type,
            metric=finding.metric,
            severity=finding.severity,
            structured_data=finding.structured_data,
            card=card.model_dump(mode="json") if card is not None else None,
        )

    async def _insert_insight(self, session, *, insight: Insight, run_id: int | None) -> None:
        """Persist a narrative insight row via the storage helper."""
        await _sql().insert_insight(
            session,
            run_id=run_id,
            insight_type=insight.insight_type,
            narrative=insight.narrative,
            findings_used=insight.findings_used,
        )

    async def _filter_existing_anomalies(self, session, anomalies: list[Anomaly]) -> list[Anomaly]:
        """Suppress anomalies already persisted by earlier rolling checks."""
        if not anomalies:
            return []

        detected_times = [a.detected_at for a in anomalies if a.detected_at is not None]
        since = min(detected_times) - timedelta(days=1) if detected_times else datetime.now(tz=UTC)
        rows = await _sql().fetch_recent_anomaly_findings(session, since)
        existing = {
            _anomaly_key_from_data(metric, structured_data) for metric, structured_data in rows
        }
        return [anomaly for anomaly in anomalies if _anomaly_key(anomaly) not in existing]

    async def _fetch_recent_findings(self, session, finding_type: str, limit: int = 5) -> list[Any]:
        """Best-effort read of the latest persisted findings of a type, for prompt context.

        Each run stores its results again, so only the newest per subject and
        period is kept; otherwise a few refreshes fill the prompt with copies.

        Trends and correlations are produced by separate Brain-1 runs; a briefing
        surfaces the most recent ones as narrative context. A read hiccup must
        never kill the briefing, so failures degrade to an empty list (the
        formatter then renders a "none detected" line).
        """
        briefings = _briefings()
        try:
            if finding_type == "trend":
                rows = await briefings.fetch_trends(session)
            elif finding_type == "correlation":
                rows = await briefings.fetch_correlations(session)
            else:
                return []
            newest: dict[tuple, Any] = {}
            for row in rows:
                subject = tuple(sorted((row.metric or "").split("~")))
                newest.setdefault((subject, row.structured_data.get("period_days")), row)
            return list(newest.values())[:limit]
        except Exception as exc:  # pragma: no cover - defensive
            log.warning("fetch of recent %s findings failed; continuing: %s", finding_type, exc)
            return []

    async def _detect_anomalies_safely(self) -> list[Anomaly]:
        """Run the detector, swallowing errors so the briefing keeps flowing.

        Anomaly detection is a *nice to have* for the narrative; a SQL
        hiccup or missing table shouldn't kill the whole daily briefing.
        Log at warning level so operators notice, return ``[]`` to keep
        the prompt well-formed.
        """
        if not self.config.analysis.anomaly_detection.enabled:
            return []
        try:
            time_basis = await self._saved_time()
            today = analytical_day(datetime.now(tz=UTC), time_basis)
            end, _ = analytical_day_bounds(today, time_basis)
            return await self.anomaly_detector.detect(lookback_days=1, end_at=end)
        except Exception as exc:  # pragma: no cover - defensive
            log.warning("anomaly detection failed; continuing briefing: %s", exc)
            return []


def _days_start_on_whole_hours(start: datetime, end: datetime, time_basis: AnalyticalTime) -> bool:
    """Whether hourly averages can be added up to local days without cutting an hour in two."""
    day, last = analytical_day(start, time_basis), analytical_day(end, time_basis)
    while day <= last:
        if analytical_day_bounds(day, time_basis)[0].minute:
            return False
        day += timedelta(days=1)
    return True


# The narrator gets plain, rounded lines with the catalog's names. Raw floats
# ("slope=0.32088987764182425") and JSON dumps were copied into briefs as-is,
# and a dumped "max" was narrated as if it were the unusual reading.
def _num_text(value: float) -> str:
    """``8357.14`` → ``8,357``; ``53.142`` → ``53.1``."""
    return f"{value:,.0f}" if abs(value) >= 100 else f"{value:.1f}"


def _p_text(p: Any) -> str | None:
    """``0.00707`` → ``p = 0.007``; anything that rounds to zero → ``p < 0.001``."""
    if not isinstance(p, int | float):
        return None
    return "p < 0.001" if p < 0.001 else f"p = {p:.3f}"


def _format_period_summary(metrics: dict[str, dict]) -> str:
    """One line per metric: this period's average, the usual level and the change."""
    if not metrics:
        return "no readings in this period"
    lines = []
    for metric_id, metric in metrics.items():
        avg = metric.get("avg")
        if not isinstance(avg, int | float):
            continue
        unit = metric_unit(metric_id)
        suffix = f" {unit}" if unit else ""
        count = metric.get("sample_count") or 0
        line = (
            f"- {metric_name(metric_id, start=True)}: average {_num_text(avg)}{suffix} "
            f"from {count} reading{'s' if count != 1 else ''}"
        )
        baseline = metric.get("baseline_avg")
        if isinstance(baseline, int | float):
            line += f"; your recent usual {_num_text(baseline)}{suffix}"
        delta = metric.get("delta_pct_vs_baseline")
        if isinstance(delta, int | float):
            line += f"; {percent_change_phrase(delta)}"
        lines.append(line)
    return "\n".join(lines) if lines else "no readings in this period"


_SEVERITY_ORDER = ("info", "watch", "alert")


def _format_anomalies_for_prompt(anomalies: list[Anomaly]) -> str:
    """One line per signal and direction, from its strongest reading.

    A single restless night leaves many unusual readings; a line for each made
    the brief repeat itself.
    """
    if not anomalies:
        return "no unusual readings vs baseline"
    groups: dict[tuple[str, str], list[Anomaly]] = {}
    for anomaly in anomalies:
        groups.setdefault((anomaly.metric, anomaly.direction), []).append(anomaly)
    lines = []
    for (metric, direction), readings in sorted(
        groups.items(), key=lambda item: -max(abs(a.magnitude) for a in item[1])
    ):
        strongest = max(readings, key=lambda a: abs(a.magnitude))
        up = direction == "up"
        line = f"- {metric_name(metric, start=True)}: {'above' if up else 'below'} your usual range"
        plain = reading_and_usual_range(metric, strongest.context)
        if plain is not None:
            extreme = f"{'highest' if up else 'lowest'} " if len(readings) > 1 else ""
            line += f", {extreme}{plain[0]} where {plain[1]} is usual"
        if len(readings) > 1:
            line += f", {len(readings)} readings"
        severity = max((a.severity for a in readings), key=_SEVERITY_ORDER.index)
        lines.append(f"{line} (severity {severity})")
    return "\n".join(lines)


def _format_trends_for_prompt(trends: list[Any]) -> str:
    """Render recent trend findings (FindingRow) as a short bullet block."""
    if not trends:
        return "no significant trends detected"
    lines = []
    for trend in trends:
        data = trend.structured_data
        metric = trend.metric or data.get("metric")
        line = (
            f"- {metric_name(metric, start=True)}: trending {data.get('direction')}"
            f"{period_phrase(data)}"
        )
        details = []
        slope = data.get("slope")
        if isinstance(slope, int | float):
            details.append(f"slope {slope:.2f} per day")
        p_text = _p_text(data.get("p_value"))
        if p_text:
            details.append(p_text)
        lines.append(line + (f" ({', '.join(details)})" if details else ""))
    return "\n".join(lines)


def _format_correlations_for_prompt(correlations: list[Any]) -> str:
    """Render recent correlation findings (FindingRow) as a short bullet block."""
    if not correlations:
        return "no notable correlations detected"
    lines = []
    for correlation in correlations:
        data = correlation.structured_data
        coefficient = data.get("coefficient")
        if not isinstance(coefficient, int | float):
            continue
        method = f"{data.get('method')} " if data.get("method") else ""
        lines.append(
            f"- {metric_name(data.get('metric_a'), start=True)} and "
            f"{metric_name(data.get('metric_b'))}: {moved_phrase(coefficient)}"
            f"{period_phrase(data)} ({method}correlation {coefficient:.2f})"
        )
    return "\n".join(lines) if lines else "no notable correlations detected"


def _finding_cards_for_brief(
    summary_metrics: dict[str, dict],
    recent_trends: list[Any],
    recent_correlations: list[Any],
) -> list[Any]:
    """Build FindingCards for the weekly Body Brief's narrative input.

    Brain-1 stays the author: the narrator receives finished, computed cards and
    only narrates them. Summary metrics come from this run; trends/correlations
    are the most recent persisted findings (already carrying their own cards on
    disk, rebuilt here from ``structured_data`` for a uniform prompt block).
    """
    cards: list[Any] = []
    for metric, metric_summary in summary_metrics.items():
        card = build_card("summary", metric, metric_summary, "info")
        if card is not None:
            cards.append(card)
    for row in recent_trends:
        card = build_card("trend", row.metric, row.structured_data, getattr(row, "severity", None))
        if card is not None:
            cards.append(card)
    for row in recent_correlations:
        card = build_card(
            "correlation", row.metric, row.structured_data, getattr(row, "severity", None)
        )
        if card is not None:
            cards.append(card)
    return cards


def _format_finding_cards_for_prompt(cards: list[Any]) -> str:
    """Render finding cards as a compact claim block for the narrator prompt."""
    if not cards:
        return "no structured findings this week"
    lines = []
    for card in cards:
        confidence = f" [{card.confidence} confidence]" if card.confidence else ""
        lines.append(f"- {card.claim}{confidence}")
        if card.next_question is not None:
            lines.append(f"    next question: {card.next_question.prose}")
    return "\n".join(lines)


def _format_week_comparison(metrics: dict[str, dict]) -> str:
    """Per-metric week-over-baseline deltas the aggregator already computed."""
    lines = [
        f"- {metric_name(name, start=True)}: "
        f"{percent_change_phrase(metric['delta_pct_vs_baseline'])} vs your recent baseline"
        for name, metric in metrics.items()
        if metric.get("delta_pct_vs_baseline") is not None
    ]
    return "\n".join(lines) if lines else "insufficient baseline for week-over-week comparison"


def _daily_data_days(metrics: dict[str, dict]) -> int:
    """Daily briefing sufficiency is day-based, not sample-count based."""
    return 1 if any((metric.get("sample_count") or 0) > 0 for metric in metrics.values()) else 0


def _canonical_anomaly_time(value: datetime | str | None) -> str | None:
    """Normalize equivalent anomaly timestamps to one dedup representation."""
    if value is None:
        return None
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value)
        except ValueError:
            return value
    if value.tzinfo is not None:
        value = value.astimezone(UTC)
    return value.isoformat()


def _anomaly_key(anomaly: Anomaly) -> tuple[str, str | None, str]:
    return (
        anomaly.metric,
        _canonical_anomaly_time(anomaly.detected_at),
        anomaly.direction,
    )


def _anomaly_key_from_data(
    metric: str | None, structured_data
) -> tuple[str | None, str | None, str | None]:
    if isinstance(structured_data, str):
        try:
            structured_data = json.loads(structured_data)
        except ValueError:
            structured_data = {}
    if not isinstance(structured_data, dict):
        structured_data = {}
    return (
        metric or structured_data.get("metric"),
        _canonical_anomaly_time(structured_data.get("detected_at")),
        structured_data.get("direction"),
    )
