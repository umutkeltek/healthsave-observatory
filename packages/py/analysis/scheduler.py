"""APScheduler-based cron for the analysis engine.

Registers jobs when their respective config blocks are
enabled:

* ``daily_briefing`` - runs the full end-to-end path once a day.
* ``anomaly_check`` - runs the detector on a 30-minute cron, persists
  findings, no LLM call.
* ``trend_analysis`` - runs weekly/monthly regression checks and persists
  structured trend findings, no LLM call.
* ``correlation_analysis`` - runs cross-metric Spearman correlation and
  persists structured correlation findings, no LLM call.
* ``weekly_summary`` - runs the weekly rollup end-to-end (aggregate +
  trends/correlations context + LLM narrative).
* ``recovery_check`` - computes the open Recovery Score from the daily
  period summary and persists a single ``recovery_score`` finding, no LLM call.

APScheduler is imported inside ``start()`` so module import stays cheap
for pytest collection (``AsyncIOScheduler()`` constructed at import time
can fail on Python 3.12+ when no event loop is running).

The cron lines are read in the time zone the person saved, so "6:00" is six in
the morning at home. The worker calls ``use_zone`` when the setting changes.
"""

from __future__ import annotations

import logging
from datetime import datetime, tzinfo

log = logging.getLogger("healthsave.analysis")


def still_needed(planned: datetime, first_in_new_zone: datetime) -> bool:
    """Whether a run planned before the zone changed has to stay.

    In the new zone today's hour may be over already; without the planned run
    that day would go without one. On the same local day the new run replaces it.
    """
    return planned.astimezone(first_in_new_zone.tzinfo).date() < first_in_new_zone.date()


class AnalysisScheduler:
    """Wrap an APScheduler instance that runs the analysis jobs.

    Every job follows the same pattern: check ``config.analysis.<job>.enabled``,
    then ``add_job`` with ``max_instances=1`` + ``coalesce=True`` to
    survive overlapping ticks.
    """

    def __init__(self, engine, config) -> None:
        """Store references; do NOT construct AsyncIOScheduler here yet."""
        self.engine = engine
        self.config = config
        self.scheduler = None
        self._zone: tzinfo | None = None
        self._crons: dict[str, str] = {}

    def start(self, zone: tzinfo | None = None) -> None:
        """Construct + start AsyncIOScheduler and register enabled jobs.

        ``zone`` is the saved time zone; None means the server's own clock.

        No-ops (and logs) when all analysis jobs are disabled so Docker
        users who want the API but not the scheduler can disable them in
        ``config.yaml``.
        """
        analysis = self.config.analysis
        jobs = {
            "daily_briefing": (analysis.daily_briefing, "run_daily_briefing"),
            "anomaly_check": (analysis.anomaly_detection, "run_anomaly_check"),
            "trend_analysis": (analysis.trend_analysis, "run_trend_analysis"),
            "correlation_analysis": (analysis.correlation_analysis, "run_correlation_analysis"),
            "weekly_summary": (analysis.weekly_summary, "run_weekly_summary"),
            "recovery_check": (analysis.recovery, "run_recovery_check"),
        }
        enabled = {job_id: job for job_id, job in jobs.items() if job[0].enabled}
        if not enabled:
            log.info("all analysis jobs disabled; scheduler not starting")
            return

        from apscheduler.schedulers.asyncio import AsyncIOScheduler

        from analysis.home_cron import HomeCron

        self.scheduler = AsyncIOScheduler()
        self._zone = zone
        for job_id, (settings, run) in enabled.items():
            self._crons[job_id] = settings.cron
            self.scheduler.add_job(
                getattr(self.engine, run),
                HomeCron(settings.cron, zone),
                id=job_id,
                max_instances=1,
                coalesce=True,
                # Another run of the type in progress (a trigger route's):
                # skip this tick, do not queue behind it.
                kwargs={"skip_if_busy": True},
            )
            log.info("registered %s cron=%s zone=%s", job_id, settings.cron, zone or "server")

        self.scheduler.start()
        log.info("AnalysisScheduler started")

    def use_zone(self, zone: tzinfo | None) -> None:
        """Move every job to ``zone``; nothing happens when it is the present one."""
        if self.scheduler is None or str(zone) == str(self._zone):
            return
        from analysis.home_cron import HomeCron

        for job_id, cron in self._crons.items():
            planned = self.scheduler.get_job(job_id).next_run_time
            moved = self.scheduler.reschedule_job(job_id, trigger=HomeCron(cron, zone))
            if still_needed(planned, moved.next_run_time):
                self.scheduler.modify_job(job_id, next_run_time=planned)
        self._zone = zone
        log.info("analysis jobs now follow %s", zone or "the server's clock")

    def shutdown(self, wait: bool = False) -> None:
        """Gracefully shut down the scheduler on FastAPI lifespan exit."""
        if self.scheduler is not None:
            self.scheduler.shutdown(wait=wait)
            self.scheduler = None
