"""``GET /api/v2/insights/correlations`` + ``POST /api/v2/insights/trigger``.

The additive v2 read surface for the analysis *output* clients consume. The
frozen v1 ``/api/insights/*`` surface is untouched; new insight surfaces land
under ``/api/v2/`` (see ``AGENTS.md`` — new client-facing reads go to v2). Plain
``dict`` responses, matching the v2 metrics read convention.

Correlations are returned newest-first; within a single run they were persisted
strongest-first (the n-of-1 experiment candidate order).
"""

from __future__ import annotations

from typing import Annotated

from analysis.llm.safety import drop_doubled_minus
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession
from storage.defaults import briefing_repository
from storage.ports import BriefingRepository

from .deps import get_session, verify_api_key
from .insights import _record_trigger_run  # reuse the pipeline_runs ledger wrapper

router = APIRouter(prefix="/api/v2/insights", dependencies=[Depends(verify_api_key)])

_CORRELATIONS_LIMIT = 200
_FINDINGS_LIMIT = 200
_BRIEFING_REPO: BriefingRepository = briefing_repository()

# Finding kinds the evidence feed renders. Mirrors the finding_type values the
# analysis engine persists (see analysis.engine); an unknown ?type is a 422.
_EVIDENCE_TYPES = frozenset({"anomaly", "trend", "correlation", "summary", "recovery_score"})


def _narrative(row) -> dict | None:
    """Shape a NarrativeRow for the wire, or None when absent."""
    if row is None:
        return None
    return {
        "insight_type": row.insight_type,
        "narrative": drop_doubled_minus(row.narrative),
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


def _run_status(row) -> dict | None:
    """Shape a RunStatusRow for the wire, or None when that job never ran.

    ``error`` is only ever non-null for ``status='failed'`` — it is the
    narrator's stored failure message, never health data.
    """
    if row is None:
        return None
    return {
        "status": row.status,
        "error": row.error_message,
        "at": row.started_at.isoformat() if row.started_at else None,
        "completed_at": row.completed_at.isoformat() if row.completed_at else None,
        "provider": row.llm_provider,
    }


def _checks(analysis) -> dict:
    """Which checks run by themselves, and when, as this server is set up."""

    def check(block, *, after_sync: bool = False) -> dict:
        return {"enabled": block.enabled, "cron": block.cron, "after_sync": after_sync}

    anomaly = analysis.anomaly_detection
    return {
        "anomaly_check": check(anomaly, after_sync=anomaly.on_ingest),
        "recovery_check": check(analysis.recovery),
        "trend_analysis": check(analysis.trend_analysis),
        "correlation_analysis": check(analysis.correlation_analysis),
        "daily_briefing": check(analysis.daily_briefing),
        "weekly_summary": check(analysis.weekly_summary),
    }


def _validate_period(period: str | None) -> str | None:
    """Return the leading day-count of a ``30d``/``90d`` period, or None."""
    if period is None:
        return None
    if not period.endswith("d") or not period[:-1].isdigit() or int(period[:-1]) <= 0:
        raise HTTPException(status_code=422, detail="Invalid period; expected format like 90d")
    return period[:-1]


@router.get("/correlations")
async def list_correlations(
    period: str | None = Query(default=None, description="Optional day window such as 30d or 90d"),
    # Annotated keeps a real int default for direct (test) calls; Query(default=…)
    # would leak the sentinel object through to the repository.
    limit: Annotated[int, Query(ge=1, le=_CORRELATIONS_LIMIT)] = _CORRELATIONS_LIMIT,
    session: AsyncSession = Depends(get_session, scope="function"),
) -> dict:
    """Persisted cross-metric correlation findings, newest first."""
    findings = await _BRIEFING_REPO.fetch_correlations(
        session, period_days=_validate_period(period), limit=limit
    )
    correlations = [
        {
            "metric_a": row.structured_data.get("metric_a"),
            "metric_b": row.structured_data.get("metric_b"),
            "coefficient": row.structured_data.get("coefficient"),
            "method": row.structured_data.get("method"),
            "period_days": row.structured_data.get("period_days"),
            "p_value": row.structured_data.get("p_value"),
            "created_at": row.created_at.isoformat() if row.created_at else None,
        }
        for row in findings
    ]
    return {"correlations": correlations, "count": len(correlations)}


@router.get("/latest")
async def latest_narratives(
    request: Request, session: AsyncSession = Depends(get_session, scope="function")
) -> dict:
    """Most recent daily-briefing + weekly-summary narratives (the weekly-brief card).

    ``runs`` carries the latest ``analysis_runs`` attempt per narrator job —
    {status, error, at, completed_at, provider} — so the card can distinguish
    "no briefing yet" from "the last attempt failed" (silent-failure review).
    """
    narratives = await _BRIEFING_REPO.latest_narratives_by_type(
        session, insight_types=("daily_briefing", "weekly_summary")
    )
    runs = await _BRIEFING_REPO.latest_runs_by_type(
        session, run_types=("daily_briefing", "weekly_summary")
    )
    return {
        "daily_briefing": _narrative(narratives.get("daily_briefing")),
        "weekly_summary": _narrative(narratives.get("weekly_summary")),
        "runs": {
            "daily_briefing": _run_status(runs.get("daily_briefing")),
            "weekly_summary": _run_status(runs.get("weekly_summary")),
        },
        "checks": _checks(request.app.state.analysis_config.analysis),
    }


_NARRATIVE_TYPES = ("daily_briefing", "weekly_summary")


@router.get("/narratives")
async def list_narratives(
    insight_type: str | None = Query(
        default=None, alias="type", description="daily_briefing or weekly_summary"
    ),
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    session: AsyncSession = Depends(get_session, scope="function"),
) -> dict:
    """Narrative history, newest first — the brief card's "previous briefs"."""
    if insight_type is not None and insight_type not in _NARRATIVE_TYPES:
        raise HTTPException(status_code=422, detail=f"unknown narrative type: {insight_type}")
    rows = await _BRIEFING_REPO.list_narratives(session, insight_type=insight_type, limit=limit)
    narratives = [_narrative(row) for row in rows]
    return {"narratives": narratives, "count": len(narratives)}


@router.get("/findings")
async def list_findings(
    finding_type: str | None = Query(
        default=None,
        alias="type",
        description="Optional finding kind (anomaly / trend / correlation / summary).",
    ),
    limit: Annotated[int, Query(ge=1, le=_FINDINGS_LIMIT)] = _FINDINGS_LIMIT,
    session: AsyncSession = Depends(get_session, scope="function"),
) -> dict:
    """Recent structured findings (the evidence feed), newest first.

    Each row carries its ``structured_data`` so the evidence card can show the
    calculation behind a finding (effect size, window, p-value, …). Optional
    ``?type=`` narrows to one kind.
    """
    if finding_type is not None and finding_type not in _EVIDENCE_TYPES:
        raise HTTPException(status_code=422, detail=f"unknown finding type: {finding_type}")
    rows = await _BRIEFING_REPO.fetch_findings(session, finding_type=finding_type, limit=limit)
    findings = [
        {
            "id": row.id,
            "finding_type": row.finding_type,
            "metric": row.metric,
            "severity": row.severity,
            "structured_data": row.structured_data,
            "created_at": row.created_at.isoformat() if row.created_at else None,
            # The FindingCard content model (additive). Legacy findings persisted
            # before the card schema carry card=null and schema_version 0.
            "card": row.card,
            "schema_version": (row.card or {}).get("schema_version", 0),
        }
        for row in rows
    ]
    return {"findings": findings, "count": len(findings)}


class TriggerBody(BaseModel):
    """v2 trigger request — extensible by ``type`` (correlation_analysis,
    recovery_check, daily_briefing, weekly_summary)."""

    type: str = "correlation_analysis"


@router.post("/trigger")
async def trigger(request: Request, body: TriggerBody | None = None) -> dict:
    """Run an analysis job on demand.

    Supports ``correlation_analysis``, ``recovery_check``, ``daily_briefing``
    and ``weekly_summary`` (the brief card's refresh — Brain-1 findings plus
    a Brain-2 narration). Each checks its config block is enabled, runs the
    engine job inline through the pipeline_runs ledger, and reports
    completed vs skipped.
    """
    body = body or TriggerBody()
    analysis = request.app.state.analysis_config.analysis

    if body.type in ("daily_briefing", "weekly_summary"):
        job_config = getattr(analysis, body.type)
        if not job_config.enabled:
            raise HTTPException(status_code=409, detail=f"{body.type} is disabled")
        engine = request.app.state.analysis_engine
        coro = (
            engine.run_daily_briefing()
            if body.type == "daily_briefing"
            else engine.run_weekly_summary()
        )
        run_id = await _record_trigger_run(request, job_kind=body.type, coro=coro)
        return {
            "status": "completed" if run_id is not None else "skipped",
            "run_type": body.type,
            "run_id": run_id,
        }

    if body.type == "correlation_analysis":
        if not analysis.correlation_analysis.enabled:
            raise HTTPException(status_code=409, detail="correlation_analysis is disabled")
        findings = await _record_trigger_run(
            request,
            job_kind="correlation_analysis",
            coro=request.app.state.analysis_engine.run_correlation_analysis(),
        )
        return {
            "status": "completed" if findings else "skipped",
            "run_type": "correlation_analysis",
            "count": len(findings),
        }

    if body.type == "recovery_check":
        if not analysis.recovery.enabled:
            raise HTTPException(status_code=409, detail="recovery is disabled")
        run_id = await _record_trigger_run(
            request,
            job_kind="recovery_check",
            coro=request.app.state.analysis_engine.run_recovery_check(),
        )
        return {
            "status": "completed" if run_id is not None else "skipped",
            "run_type": "recovery_check",
            "run_id": run_id,
        }

    raise HTTPException(status_code=400, detail=f"Unsupported type: {body.type}")
