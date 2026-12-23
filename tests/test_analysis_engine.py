"""Unit tests for :class:`analysis.engine.AnalysisEngine.run_daily_briefing`.

Extends the Phase 1 ``FakeSession`` discipline: no live DB, async mock
stands in for the LLM client. Covers success, empty-summary skip, and
LLM-failure re-raise paths.
"""

from __future__ import annotations

import json
import sys
from datetime import UTC, date, datetime
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from analysis.config import AnalysisConfig  # noqa: E402
from analysis.engine import AnalysisEngine, _format_anomalies_for_prompt  # noqa: E402
from analysis.llm.client import InsightResult, LLMUnavailableError  # noqa: E402
from analysis.statistical.aggregator import DataAggregator  # noqa: E402
from analysis.statistical.finding_cards import build_card  # noqa: E402
from analysis.types import Anomaly, Correlation, Finding, PeriodSummary, Trend  # noqa: E402
from contracts.analytical_time import AnalyticalTime  # noqa: E402
from contracts.findings import FINDING_CARD_SCHEMA_VERSION, FindingCard  # noqa: E402


class _Row:
    def __init__(self, **kwargs):
        self.__dict__.update(kwargs)


class _Result:
    def __init__(self, row=None, rows=None):
        self._row = row
        self._rows = list(rows) if rows is not None else ([] if row is None else [row])

    def fetchone(self):
        return self._row

    def first(self):
        return self._row

    def fetchall(self):
        return list(self._rows)


class _Savepoint:
    def __init__(self) -> None:
        self.state = "open"

    async def commit(self) -> None:
        self.state = "released"

    async def rollback(self) -> None:
        self.state = "rolled_back"


class _FakeSession:
    """Async session stub recording every SQL statement.

    ``run_queue`` supplies the ``RETURNING id`` rows (first call: run_id,
    second call: finding_id). Other ``execute`` calls return an empty
    ``_Result`` - the engine only reads rows from the INSERT...RETURNING
    statements. The run-type advisory lock answers ``lock_available``
    (another run of the same type holds it when False).
    """

    def __init__(
        self,
        run_queue: list[int],
        select_queue: list[list[_Row]] | None = None,
        *,
        lock_available: bool = True,
    ):
        self.calls: list[tuple[str, dict]] = []
        self.committed = False
        self.savepoints: list[_Savepoint] = []
        self._queue = list(run_queue)
        self._select_queue = list(select_queue or [])
        self.lock_available = lock_available

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    async def execute(self, statement, params=None):
        sql = " ".join(str(statement).split())
        self.calls.append((sql, params or {}))
        if "pg_try_advisory_xact_lock" in sql:
            return _Result(_Row(locked=self.lock_available))
        if "pg_advisory_xact_lock" in sql:
            return _Result()  # the blocking lock: returns once the holder commits
        if sql.startswith("SELECT") and self._select_queue:
            rows = self._select_queue.pop(0)
            return _Result(row=rows[0] if rows else None, rows=rows)
        if "RETURNING id" in sql and self._queue:
            return _Result(_Row(id=self._queue.pop(0)))
        return _Result()

    async def commit(self):
        self.committed = True

    async def begin_nested(self):
        savepoint = _Savepoint()
        self.savepoints.append(savepoint)
        return savepoint

    def all_insert_params_for(self, table_name: str) -> list[dict]:
        needle = f"INSERT INTO {table_name}"
        return [params for sql, params in self.calls if needle in sql]

    def all_update_statements(self) -> list[tuple[str, dict]]:
        return [(sql, params) for sql, params in self.calls if sql.startswith("UPDATE")]


def _make_engine(session, aggregator_return, llm_mock):
    """Build an AnalysisEngine wired to the supplied fakes."""

    def factory():
        return session

    engine = AnalysisEngine(factory, llm_mock, AnalysisConfig())
    engine.aggregator.summarize_period = AsyncMock(return_value=aggregator_return)
    return engine


def _make_plain_engine(session, config=None):
    def factory():
        return session

    return AnalysisEngine(factory, AsyncMock(), config or AnalysisConfig())


@pytest.mark.asyncio
async def test_run_daily_briefing_success_writes_run_finding_and_insight():
    session = _FakeSession(run_queue=[101, 202])  # run_id=101, finding_id=202
    summary = PeriodSummary(
        period="daily",
        metrics={
            "heart_rate": {
                "avg_bpm": 65.0,
                "min_bpm": 55,
                "max_bpm": 120,
                "sample_count": 24,
                "baseline_avg_bpm": 62.0,
                "delta_pct_vs_baseline": 4.84,
            }
        },
    )
    llm_mock = AsyncMock()
    llm_mock.generate_insight.return_value = InsightResult(
        narrative="Great morning. Not medical advice.",
        tokens_in=42,
        tokens_out=77,
        model="ollama/llama3.1:8b",
        insight_type="daily_briefing",
    )

    engine = _make_engine(session, summary, llm_mock)
    run_id = await engine.run_daily_briefing()

    assert run_id == 101
    assert session.committed is True
    # Run row was inserted and later updated to 'completed'
    assert len(session.all_insert_params_for("analysis_runs")) == 1
    # Finding row inserted once
    finding_inserts = session.all_insert_params_for("analysis_findings")
    assert len(finding_inserts) == 1
    assert finding_inserts[0]["metric"] == "heart_rate"
    assert finding_inserts[0]["severity"] == "info"
    # Insight row inserted once with findings_used pointing at finding_id 202
    insight_inserts = session.all_insert_params_for("analysis_insights")
    assert len(insight_inserts) == 1
    assert insight_inserts[0]["findings_used"] == [202]
    assert insight_inserts[0]["insight_type"] == "daily_briefing"
    # Final UPDATE to analysis_runs is the 'completed' transition
    updates = session.all_update_statements()
    assert any(
        "status = 'completed'" in sql and params.get("tokens_in") == 42 for sql, params in updates
    )
    llm_mock.generate_insight.assert_awaited_once()
    # Primary served → no failover audit event
    assert session.all_insert_params_for("intelligence_audit_events") == []


@pytest.mark.asyncio
async def test_run_daily_briefing_persists_failover_audit_event():
    """A brief served by a fallback leaves a narrator_failover audit event
    so /api/v2/receipts shows the provider switch (silent-failure review)."""
    from analysis.llm.client import FailoverAttempt

    session = _FakeSession(run_queue=[101, 202])
    summary = PeriodSummary(
        period="daily",
        metrics={"heart_rate": {"avg_bpm": 65.0, "sample_count": 24}},
    )
    llm_mock = AsyncMock()
    llm_mock.generate_insight.return_value = InsightResult(
        narrative="Fallback narrative. Not medical advice.",
        tokens_in=10,
        tokens_out=20,
        model="openrouter/gemini-2.5-flash-lite",
        insight_type="daily_briefing",
        failovers=[FailoverAttempt(candidate="deepseek/deepseek-chat", error="timeout after 60s")],
    )

    engine = _make_engine(session, summary, llm_mock)
    run_id = await engine.run_daily_briefing()

    assert run_id == 101
    audit_inserts = session.all_insert_params_for("intelligence_audit_events")
    assert len(audit_inserts) == 1
    assert audit_inserts[0]["event_type"] == "narrator_failover"
    metadata = json.loads(audit_inserts[0]["metadata"])
    assert metadata["insight_type"] == "daily_briefing"
    assert metadata["served_by"] == "openrouter/gemini-2.5-flash-lite"
    assert metadata["failed_candidates"] == [
        {"candidate": "deepseek/deepseek-chat", "error": "timeout after 60s"}
    ]


@pytest.mark.asyncio
async def test_failover_audit_write_failure_does_not_fail_the_briefing(monkeypatch):
    """The audit write is best-effort: a missing intelligence_audit_events
    table (pre-migration-017 DB) must not kill a brief that already succeeded."""
    from analysis.llm.client import FailoverAttempt
    from storage.timescale import intelligence as intelligence_module

    session = _FakeSession(run_queue=[101, 202])
    summary = PeriodSummary(
        period="daily",
        metrics={"heart_rate": {"avg_bpm": 65.0, "sample_count": 24}},
    )
    llm_mock = AsyncMock()
    llm_mock.generate_insight.return_value = InsightResult(
        narrative="Fallback narrative. Not medical advice.",
        tokens_in=10,
        tokens_out=20,
        model="ollama/llama3.2:3b",
        insight_type="daily_briefing",
        failovers=[FailoverAttempt(candidate="deepseek/deepseek-chat", error="boom")],
    )
    monkeypatch.setattr(
        intelligence_module.default_repository,
        "record_audit",
        AsyncMock(side_effect=RuntimeError("relation does not exist")),
    )

    engine = _make_engine(session, summary, llm_mock)
    run_id = await engine.run_daily_briefing()

    assert run_id == 101
    assert session.committed is True
    # On PostgreSQL the failed INSERT aborts the transaction; only rolling
    # back to the savepoint keeps the brief's later writes alive
    # (tests/e2e/test_intelligence_audit_e2e.py proves it on a real DB).
    assert [savepoint.state for savepoint in session.savepoints] == ["rolled_back"]


@pytest.mark.asyncio
async def test_run_daily_briefing_skips_when_summary_is_empty():
    session = _FakeSession(run_queue=[303])
    empty_summary = PeriodSummary(period="daily", metrics={})
    llm_mock = AsyncMock()

    engine = _make_engine(session, empty_summary, llm_mock)
    run_id = await engine.run_daily_briefing()

    # Skipped runs return None so the trigger route can distinguish
    # "completed with insight" from "nothing to narrate".
    assert run_id is None
    # LLM never called on empty-data path
    llm_mock.generate_insight.assert_not_awaited()
    # No finding row, no insight row
    assert session.all_insert_params_for("analysis_findings") == []
    assert session.all_insert_params_for("analysis_insights") == []
    # Status updated to 'skipped' (run row 303 is still persisted for audit)
    updates = session.all_update_statements()
    assert any("status = 'skipped'" in sql for sql, _ in updates)
    assert any(params.get("id") == 303 for _, params in updates)
    assert session.committed is True


@pytest.mark.asyncio
async def test_run_daily_briefing_persists_anomaly_findings_and_includes_them_in_prompt():
    """Phase 2: detector-supplied anomalies become finding rows + prompt lines."""
    # run_id=900, hr_finding_id=901, hrv_finding_id=902, anomaly_finding_id=903.
    session = _FakeSession(run_queue=[900, 901, 902, 903])
    summary = PeriodSummary(
        period="daily",
        metrics={
            "heart_rate": {
                "avg_bpm": 72.0,
                "min_bpm": 58,
                "max_bpm": 140,
                "sample_count": 24,
                "baseline_avg_bpm": 65.0,
                "delta_pct_vs_baseline": 10.77,
            },
            "hrv": {
                "avg_ms": 38.0,
                "min_ms": 20,
                "max_ms": 62,
                "sample_count": 18,
                "baseline_avg_ms": 52.0,
                "delta_pct_vs_baseline": -26.92,
            },
        },
    )
    llm_mock = AsyncMock()
    llm_mock.generate_insight.return_value = InsightResult(
        narrative="Your HRV dipped yesterday. Not medical advice.",
        tokens_in=50,
        tokens_out=80,
        model="ollama/llama3.1:8b",
        insight_type="daily_briefing",
    )

    engine = _make_engine(session, summary, llm_mock)
    engine.config.analysis.anomaly_detection.enabled = True
    engine.anomaly_detector.detect = AsyncMock(
        return_value=[Anomaly(metric="hrv", magnitude=-3.1, direction="down", severity="alert")]
    )

    run_id = await engine.run_daily_briefing()

    assert run_id == 900
    # Three finding rows: HR summary + HRV summary + HRV anomaly
    findings = session.all_insert_params_for("analysis_findings")
    assert len(findings) == 3
    assert findings[0]["finding_type"] == "summary"
    assert findings[0]["metric"] == "heart_rate"
    assert findings[1]["finding_type"] == "summary"
    assert findings[1]["metric"] == "hrv"
    assert findings[2]["finding_type"] == "anomaly"
    assert findings[2]["metric"] == "hrv"
    assert findings[2]["severity"] == "alert"

    # Insight references all summary/anomaly finding ids.
    insight_inserts = session.all_insert_params_for("analysis_insights")
    assert insight_inserts[0]["findings_used"] == [901, 902, 903]

    # Anomalies were formatted into the LLM prompt.
    prompt_arg = llm_mock.generate_insight.await_args.args[0]
    assert "Heart rate variability (SDNN): below your usual range" in prompt_arg
    assert "(severity alert)" in prompt_arg


def test_prompt_names_each_signal_once_however_many_readings_were_unusual():
    readings = [(-2.2, "info", 28.0), (-2.9, "watch", 21.4), (-2.4, "info", 26.0)]
    anomalies = [
        Anomaly(
            metric="hrv",
            magnitude=z,
            direction="down",
            severity=severity,
            detected_at=datetime(2026, 12, 23, hour, tzinfo=UTC),
            context={"value": value, "baseline_mean": 46.6, "baseline_stddev": 8.7},
        )
        for hour, (z, severity, value) in enumerate(readings, start=1)
    ]
    anomalies.append(
        Anomaly(metric="heart_rate", magnitude=3.4, direction="up", severity="alert", context={})
    )

    block = _format_anomalies_for_prompt(anomalies)

    assert block.splitlines() == [
        "- Heart rate: above your usual range (severity alert)",
        "- Heart rate variability (SDNN): below your usual range, "
        "lowest 21 ms where 38 to 55 ms is usual, 3 readings (severity watch)",
    ]


def test_prompt_never_calls_a_normal_reading_the_lowest_of_the_unusual_ones():
    anomalies = [
        Anomaly(
            metric="hrv",
            magnitude=z,
            direction=direction,
            severity="info",
            context={"value": value, "baseline_mean": 46.6, "baseline_stddev": 8.7},
        )
        for z, direction, value in [(-2.2, "down", 28.0), (2.3, "up", 66.6)]
    ]

    lines = _format_anomalies_for_prompt(anomalies).splitlines()

    assert lines == [
        "- Heart rate variability (SDNN): above your usual range, "
        "67 ms where 38 to 55 ms is usual (severity info)",
        "- Heart rate variability (SDNN): below your usual range, "
        "28 ms where 38 to 55 ms is usual (severity info)",
    ]


@pytest.mark.asyncio
async def test_run_daily_briefing_persists_hrv_only_summary_and_reports_data_available():
    """HRV-only data should still be auditable and should not report 0/1 data."""
    session = _FakeSession(run_queue=[1100, 1101])
    summary = PeriodSummary(
        period="daily",
        metrics={
            "hrv": {
                "avg_ms": 40.0,
                "min_ms": 25,
                "max_ms": 60,
                "sample_count": 18,
                "baseline_avg_ms": 52.0,
                "delta_pct_vs_baseline": -23.0,
            }
        },
    )
    llm_mock = AsyncMock()
    llm_mock.generate_insight.return_value = InsightResult(
        narrative="Your HRV was lower yesterday. Not medical advice.",
        tokens_in=10,
        tokens_out=20,
        model="ollama/llama3.1:8b",
        insight_type="daily_briefing",
    )

    engine = _make_engine(session, summary, llm_mock)
    run_id = await engine.run_daily_briefing()

    assert run_id == 1100
    findings = session.all_insert_params_for("analysis_findings")
    assert len(findings) == 1
    assert findings[0]["finding_type"] == "summary"
    assert findings[0]["metric"] == "hrv"
    prompt_arg = llm_mock.generate_insight.await_args.args[0]
    assert "Days with data in this period: 1." in prompt_arg


@pytest.mark.asyncio
async def test_run_daily_briefing_anomaly_detector_failure_does_not_fail_the_briefing():
    """Detector errors are swallowed; briefing proceeds with an empty anomaly list."""
    session = _FakeSession(run_queue=[1000, 1001])
    summary = PeriodSummary(
        period="daily",
        metrics={
            "heart_rate": {
                "avg_bpm": 68.0,
                "min_bpm": 55,
                "max_bpm": 120,
                "sample_count": 24,
                "baseline_avg_bpm": 65.0,
                "delta_pct_vs_baseline": 4.6,
            }
        },
    )
    llm_mock = AsyncMock()
    llm_mock.generate_insight.return_value = InsightResult(
        narrative="All clear. Not medical advice.",
        tokens_in=10,
        tokens_out=20,
        model="ollama/llama3.1:8b",
        insight_type="daily_briefing",
    )

    engine = _make_engine(session, summary, llm_mock)
    engine.config.analysis.anomaly_detection.enabled = True
    engine.anomaly_detector.detect = AsyncMock(side_effect=RuntimeError("boom"))

    run_id = await engine.run_daily_briefing()

    assert run_id == 1000
    # Only the HR summary finding is inserted - no anomalies.
    findings = session.all_insert_params_for("analysis_findings")
    assert len(findings) == 1
    assert findings[0]["finding_type"] == "summary"

    # Prompt still well-formed.
    prompt_arg = llm_mock.generate_insight.await_args.args[0]
    assert "no unusual readings vs baseline" in prompt_arg


@pytest.mark.asyncio
async def test_run_anomaly_check_persists_findings_without_calling_llm():
    """``run_anomaly_check`` is the lightweight cron variant - no LLM."""
    session = _FakeSession(run_queue=[2000, 2001, 2002])
    llm_mock = AsyncMock()

    config = AnalysisConfig.model_validate({"analysis": {"anomaly_detection": {"enabled": True}}})

    def factory():
        return session

    engine = AnalysisEngine(factory, llm_mock, config)
    engine.anomaly_detector.detect = AsyncMock(
        return_value=[
            Anomaly(metric="heart_rate", magnitude=2.7, direction="up", severity="watch"),
            Anomaly(metric="hrv", magnitude=-3.2, direction="down", severity="alert"),
        ]
    )

    run_id = await engine.run_anomaly_check()

    assert run_id == 2000
    # analysis_runs row is ``anomaly_check``
    run_inserts = session.all_insert_params_for("analysis_runs")
    assert len(run_inserts) == 1
    assert run_inserts[0]["run_type"] == "anomaly_check"
    # Two anomaly finding rows.
    findings = session.all_insert_params_for("analysis_findings")
    assert len(findings) == 2
    assert {f["metric"] for f in findings} == {"heart_rate", "hrv"}
    # Runs completes (not skipped).
    updates = session.all_update_statements()
    assert any("status = 'completed'" in sql for sql, _ in updates)
    # LLM never called.
    llm_mock.generate_insight.assert_not_awaited()


@pytest.mark.asyncio
async def test_run_anomaly_check_skips_when_detector_finds_nothing():
    """Empty anomaly list → skipped run, no findings inserted."""
    session = _FakeSession(run_queue=[3000])
    llm_mock = AsyncMock()
    config = AnalysisConfig.model_validate({"analysis": {"anomaly_detection": {"enabled": True}}})

    def factory():
        return session

    engine = AnalysisEngine(factory, llm_mock, config)
    engine.anomaly_detector.detect = AsyncMock(return_value=[])

    run_id = await engine.run_anomaly_check()

    assert run_id is None
    assert session.all_insert_params_for("analysis_findings") == []
    updates = session.all_update_statements()
    assert any("status = 'skipped'" in sql for sql, _ in updates)


@pytest.mark.asyncio
async def test_run_anomaly_check_respects_recent_cooldown_without_creating_run():
    """Cooldown is checked before creating another analysis_runs row."""
    session = _FakeSession(run_queue=[4000], select_queue=[[_Row(id=3999)]])
    llm_mock = AsyncMock()
    config = AnalysisConfig.model_validate(
        {"analysis": {"anomaly_detection": {"enabled": True, "cooldown_minutes": 15}}}
    )

    def factory():
        return session

    engine = AnalysisEngine(factory, llm_mock, config)
    engine.anomaly_detector.detect = AsyncMock(return_value=[])

    run_id = await engine.run_anomaly_check()

    assert run_id is None
    assert session.all_insert_params_for("analysis_runs") == []
    engine.anomaly_detector.detect.assert_not_awaited()


@pytest.mark.asyncio
async def test_run_anomaly_check_dedupes_already_persisted_anomalies():
    """Rolling checks should not insert the same anomaly every cron tick."""
    observed_at = datetime(2026, 4, 19, 12, 0, tzinfo=UTC)
    existing_anomaly = Anomaly(
        metric="heart_rate",
        magnitude=3.0,
        direction="up",
        severity="alert",
        detected_at=observed_at,
    )
    existing = _Row(
        metric="heart_rate",
        structured_data=existing_anomaly.model_dump(mode="json"),
    )
    session = _FakeSession(run_queue=[5000, 5001], select_queue=[[], [existing]])
    llm_mock = AsyncMock()
    config = AnalysisConfig.model_validate(
        {"analysis": {"anomaly_detection": {"enabled": True, "cooldown_minutes": 15}}}
    )

    def factory():
        return session

    engine = AnalysisEngine(factory, llm_mock, config)
    engine.anomaly_detector.detect = AsyncMock(
        return_value=[
            Anomaly(
                metric="heart_rate",
                magnitude=3.0,
                direction="up",
                severity="alert",
                detected_at=observed_at,
            ),
            Anomaly(metric="hrv", magnitude=-3.2, direction="down", severity="alert"),
        ]
    )

    run_id = await engine.run_anomaly_check()

    assert run_id == 5000
    findings = session.all_insert_params_for("analysis_findings")
    assert len(findings) == 1
    assert findings[0]["metric"] == "hrv"


# Every run method and what it returns when it did no work.
_RUN_METHODS = [
    ("run_daily_briefing", None),
    ("run_anomaly_check", None),
    ("run_weekly_summary", None),
    ("run_trend_analysis", []),
    ("run_correlation_analysis", []),
    ("run_recovery_check", None),
]


def _engine_with_mocked_collaborators(session):
    engine = _make_plain_engine(session)
    engine.aggregator.summarize_period = AsyncMock(
        return_value=PeriodSummary(period="daily", metrics={})
    )
    engine.anomaly_detector.detect = AsyncMock(return_value=[])
    engine.trend_analyzer.analyze = AsyncMock(return_value=None)
    engine.correlation_analyzer.analyze = AsyncMock(return_value=[])
    return engine


def _lock_calls(session) -> list[dict]:
    return [params for sql, params in session.calls if "pg_try_advisory_xact_lock" in sql]


@pytest.mark.asyncio
@pytest.mark.parametrize(("method_name", "skipped"), _RUN_METHODS)
async def test_run_skips_without_a_run_row_while_another_run_of_its_type_holds_the_lock(
    method_name, skipped
):
    """M16: a scheduled run (or the per-batch anomaly check) that finds another
    run of its type in progress does no work and returns the run's ordinary
    "skipped" value. Trigger routes wait instead (see the test below)."""
    session = _FakeSession(run_queue=[7000, 7001], lock_available=False)
    engine = _engine_with_mocked_collaborators(session)

    result = await getattr(engine, method_name)(skip_if_busy=True)

    assert result == skipped
    assert len(_lock_calls(session)) == 1
    assert len(session.calls) == 1  # the lock attempt is the only statement
    assert session.all_insert_params_for("analysis_runs") == []
    assert not session.committed
    engine.aggregator.summarize_period.assert_not_awaited()
    engine.anomaly_detector.detect.assert_not_awaited()
    engine.trend_analyzer.analyze.assert_not_awaited()
    engine.correlation_analyzer.analyze.assert_not_awaited()
    engine.llm_client.generate_insight.assert_not_awaited()


# The routes that trigger a run (/api/insights/trigger, /api/v2/insights/trigger)
# call these with no arguments. From their caller's view a run must behave as
# it did before the lock: never answer "skipped" because another run of the
# type is in progress. They wait for it, then run.
_TRIGGERABLE = [
    ("run_daily_briefing", "daily_briefing"),
    ("run_weekly_summary", "weekly_summary"),
    ("run_trend_analysis", "trend_analysis"),
    ("run_correlation_analysis", "correlation_analysis"),
    ("run_recovery_check", "recovery_check"),
]


@pytest.mark.asyncio
@pytest.mark.parametrize(("method_name", "run_type"), _TRIGGERABLE)
async def test_a_triggered_run_waits_for_a_run_in_progress_then_runs(method_name, run_type):
    session = _FakeSession(run_queue=[7300, 7301], lock_available=False)
    engine = _engine_with_mocked_collaborators(session)

    await getattr(engine, method_name)()

    statements = [sql for sql, _params in session.calls]
    assert "pg_advisory_xact_lock" in statements[0], "the blocking lock, not the try-lock"
    assert not any("pg_try_advisory_xact_lock" in sql for sql in statements)
    assert [p["run_type"] for p in session.all_insert_params_for("analysis_runs")] == [run_type]


@pytest.mark.asyncio
@pytest.mark.parametrize(("method_name", "_skipped"), _RUN_METHODS)
async def test_run_takes_its_lock_in_the_transaction_that_writes_its_run_row(method_name, _skipped):
    """The lock is transaction-scoped: it is taken first, on the session that
    inserts the ``analysis_runs`` row, and lasts until that run commits or
    rolls back."""
    session = _FakeSession(run_queue=[7100, 7101])
    engine = _engine_with_mocked_collaborators(session)

    await getattr(engine, method_name)(skip_if_busy=True)

    statements = [sql for sql, _params in session.calls]
    assert "pg_try_advisory_xact_lock" in statements[0]
    run_insert = next(i for i, sql in enumerate(statements) if "INSERT INTO analysis_runs" in sql)
    assert run_insert > 0
    assert not any("pg_try_advisory_xact_lock" in sql for sql in statements[1:])


@pytest.mark.asyncio
async def test_each_run_type_has_its_own_lock():
    """Different run types never turn each other away."""
    keys = []
    for method_name, _skipped in _RUN_METHODS:
        session = _FakeSession(run_queue=[], lock_available=False)
        await getattr(_engine_with_mocked_collaborators(session), method_name)(skip_if_busy=True)
        (params,) = _lock_calls(session)
        keys.append(tuple(sorted(params.items())))

    assert len(set(keys)) == len(_RUN_METHODS)


@pytest.mark.asyncio
async def test_run_anomaly_check_reads_the_cooldown_only_after_it_holds_the_lock():
    """A check that waited out another one must see that run once it commits."""
    session = _FakeSession(run_queue=[7200], select_queue=[[_Row(id=7199)]])
    config = AnalysisConfig.model_validate(
        {"analysis": {"anomaly_detection": {"enabled": True, "cooldown_minutes": 15}}}
    )
    engine = _make_plain_engine(session, config)
    engine.anomaly_detector.detect = AsyncMock(return_value=[])

    assert await engine.run_anomaly_check() is None

    statements = [sql for sql, _params in session.calls]
    assert len(statements) == 2
    assert "pg_try_advisory_xact_lock" in statements[0]
    assert "FROM analysis_runs" in statements[1]
    assert session.all_insert_params_for("analysis_runs") == []


@pytest.mark.asyncio
async def test_run_trend_analysis_persists_detected_trends_without_calling_llm():
    """Phase 2b: trend analysis stores structured trend findings only."""
    session = _FakeSession(run_queue=[6000, 6001, 6002])
    config = AnalysisConfig.model_validate({"analysis": {"trend_analysis": {"enabled": True}}})
    engine = _make_plain_engine(session, config)
    engine.trend_analyzer.analyze = AsyncMock(
        side_effect=[
            Trend(
                metric="heart_rate",
                slope=0.42,
                direction="up",
                period_days=30,
                p_value=0.004,
                confidence="high",
            ),
            Trend(
                metric="hrv",
                slope=-0.9,
                direction="down",
                period_days=30,
                p_value=0.02,
                confidence="medium",
            ),
        ]
    )

    findings = await engine.run_trend_analysis()

    assert [finding.metric for finding in findings] == ["heart_rate", "hrv"]
    run_inserts = session.all_insert_params_for("analysis_runs")
    assert run_inserts[0]["run_type"] == "trend_analysis"
    finding_inserts = session.all_insert_params_for("analysis_findings")
    assert len(finding_inserts) == 2
    assert {row["finding_type"] for row in finding_inserts} == {"trend"}
    assert finding_inserts[0]["metric"] == "heart_rate"
    assert '"slope": 0.42' in finding_inserts[0]["structured_data"]
    updates = session.all_update_statements()
    assert any("status = 'completed'" in sql for sql, _ in updates)
    engine.llm_client.generate_insight.assert_not_awaited()


@pytest.mark.asyncio
async def test_run_trend_analysis_skips_when_no_metric_has_significant_trend():
    session = _FakeSession(run_queue=[7000])
    config = AnalysisConfig.model_validate({"analysis": {"trend_analysis": {"enabled": True}}})
    engine = _make_plain_engine(session, config)
    engine.trend_analyzer.analyze = AsyncMock(side_effect=[None, None])

    findings = await engine.run_trend_analysis()

    assert findings == []
    assert session.all_insert_params_for("analysis_findings") == []
    updates = session.all_update_statements()
    assert any("status = 'skipped'" in sql for sql, _ in updates)


@pytest.mark.asyncio
async def test_run_correlation_analysis_persists_findings_strongest_first():
    """Phase 2b: correlations become structured findings, ranked, no LLM."""
    session = _FakeSession(run_queue=[8000, 8001, 8002])
    config = AnalysisConfig.model_validate(
        {"analysis": {"correlation_analysis": {"enabled": True}}}
    )
    engine = _make_plain_engine(session, config)
    engine.correlation_analyzer.analyze = AsyncMock(
        return_value=[
            Correlation(
                metric_a="vital.hrv_sdnn",
                metric_b="vital.resting_heart_rate",
                coefficient=-0.82,
                period_days=90,
                p_value=0.0001,
            ),
            Correlation(
                metric_a="activity.steps",
                metric_b="activity.active_energy",
                coefficient=0.61,
                period_days=90,
                p_value=0.002,
            ),
        ]
    )

    findings = await engine.run_correlation_analysis()

    assert [f.metric for f in findings] == [
        "vital.hrv_sdnn~vital.resting_heart_rate",
        "activity.steps~activity.active_energy",
    ]
    run_inserts = session.all_insert_params_for("analysis_runs")
    assert run_inserts[0]["run_type"] == "correlation_analysis"
    finding_inserts = session.all_insert_params_for("analysis_findings")
    assert len(finding_inserts) == 2
    assert {row["finding_type"] for row in finding_inserts} == {"correlation"}
    assert '"coefficient": -0.82' in finding_inserts[0]["structured_data"]
    updates = session.all_update_statements()
    assert any("status = 'completed'" in sql for sql, _ in updates)
    engine.llm_client.generate_insight.assert_not_awaited()


@pytest.mark.asyncio
async def test_run_correlation_analysis_skips_when_no_correlations():
    session = _FakeSession(run_queue=[9000])
    config = AnalysisConfig.model_validate(
        {"analysis": {"correlation_analysis": {"enabled": True}}}
    )
    engine = _make_plain_engine(session, config)
    engine.correlation_analyzer.analyze = AsyncMock(return_value=[])

    findings = await engine.run_correlation_analysis()

    assert findings == []
    assert session.all_insert_params_for("analysis_findings") == []
    updates = session.all_update_statements()
    assert any("status = 'skipped'" in sql for sql, _ in updates)


@pytest.mark.asyncio
async def test_run_recovery_check_persists_recovery_score_finding_without_llm():
    """Recovery check maps the daily summary to one recovery_score finding."""
    session = _FakeSession(run_queue=[8500, 8501])  # run_id=8500, finding_id=8501
    summary = PeriodSummary(
        period="daily",
        metrics={
            "vital.hrv_sdnn": {
                "avg": 60.0,
                "baseline_avg": 50.0,
                "delta_pct_vs_baseline": 20.0,
                "sample_count": 1,
            },
            "vital.resting_heart_rate": {
                "avg": 48.0,
                "baseline_avg": 52.0,
                "delta_pct_vs_baseline": -7.7,
                "sample_count": 1,
            },
            "vital.respiratory_rate": {
                "avg": 14.0,
                "baseline_avg": 15.0,
                "delta_pct_vs_baseline": -6.7,
                "sample_count": 1,
            },
        },
    )
    engine = _make_engine(session, summary, AsyncMock())

    run_id = await engine.run_recovery_check()

    assert run_id == 8500
    run_inserts = session.all_insert_params_for("analysis_runs")
    assert run_inserts[0]["run_type"] == "recovery_check"
    finding_inserts = session.all_insert_params_for("analysis_findings")
    assert len(finding_inserts) == 1
    assert finding_inserts[0]["finding_type"] == "recovery_score"
    assert finding_inserts[0]["metric"] == "recovery"
    assert '"score":' in finding_inserts[0]["structured_data"]
    updates = session.all_update_statements()
    assert any("status = 'completed'" in sql for sql, _ in updates)
    engine.llm_client.generate_insight.assert_not_awaited()


@pytest.mark.asyncio
async def test_run_recovery_check_skips_when_evidence_is_too_thin():
    """Fewer than three qualified inputs → skipped, no authoritative score."""
    session = _FakeSession(run_queue=[8550])
    summary = PeriodSummary(
        period="daily",
        metrics={
            "vital.hrv_sdnn": {
                "avg": 60.0,
                "baseline_avg": 50.0,
                "delta_pct_vs_baseline": 20.0,
                "sample_count": 1,
            },
            "vital.resting_heart_rate": {
                "avg": 48.0,
                "baseline_avg": 52.0,
                "delta_pct_vs_baseline": -7.7,
                "sample_count": 1,
            },
        },
    )
    engine = _make_engine(session, summary, AsyncMock())

    run_id = await engine.run_recovery_check()

    assert run_id is None
    assert session.all_insert_params_for("analysis_findings") == []
    assert any("status = 'skipped'" in sql for sql, _ in session.all_update_statements())


@pytest.mark.asyncio
async def test_run_recovery_check_skips_when_no_signal_present():
    """No usable recovery signal → skipped run, no fabricated score persisted."""
    session = _FakeSession(run_queue=[8600])
    engine = _make_engine(session, PeriodSummary(period="daily", metrics={}), AsyncMock())

    run_id = await engine.run_recovery_check()

    assert run_id is None
    assert session.all_insert_params_for("analysis_findings") == []
    updates = session.all_update_statements()
    assert any("status = 'skipped'" in sql for sql, _ in updates)


@pytest.mark.asyncio
async def test_fetch_metric_daily_series_maps_rows_to_day_value_and_skips_nulls(monkeypatch):
    """The injected fetcher turns canonical daily rows into a {day: value} map,
    dropping rows missing a day or value."""
    import storage.timescale.analysis as analysis_sql

    d1, d2 = date(2026, 5, 1), date(2026, 5, 2)
    canned = [
        _Row(day=d1, value=55.0, sample_count=10),
        _Row(day=d2, value=58.0, sample_count=12),
        _Row(day=None, value=99.0, sample_count=1),  # no day → dropped
        _Row(day=date(2026, 5, 3), value=None, sample_count=0),  # no value → dropped
    ]

    calls: list[dict] = []

    async def fake_fetch(session, metric_id, start, end, **kwargs):
        calls.append({"start": start, "end": end, **kwargs})
        return canned

    monkeypatch.setattr(analysis_sql, "fetch_metric_daily_series", fake_fetch)

    engine = _make_plain_engine(_FakeSession(run_queue=[]))

    async def analytical_time(_session):
        from contracts.analytical_time import AnalyticalTime

        return AnalyticalTime("Europe/Istanbul", 240)

    monkeypatch.setattr(engine, "_analytical_time", analytical_time)
    series = await engine._fetch_metric_daily_series("vital.hrv_sdnn", days=90)

    assert series == {d1: 55.0, d2: 58.0}
    assert calls[0]["time_zone"] == "Europe/Istanbul"
    assert calls[0]["day_boundary_minutes"] == 240
    assert calls[0]["end"].minute == 0


@pytest.mark.asyncio
async def test_fetch_trend_daily_values_falls_back_to_raw_heart_rate(monkeypatch):
    """The engine adapter owns storage-specific HR hourly/raw fallback."""
    import storage.timescale.analysis as analysis_sql

    calls: list[str] = []
    raw_rows = [_Row(day=date(2026, 5, 1), value=72.0, sample_count=24)]

    async def fake_hourly(session, start, end, **days):
        calls.append("hourly")
        return []

    async def fake_raw(session, start, end, **days):
        calls.append("raw")
        return raw_rows

    monkeypatch.setattr(analysis_sql, "fetch_heart_rate_daily_from_hourly", fake_hourly)
    monkeypatch.setattr(analysis_sql, "fetch_heart_rate_daily_from_raw", fake_raw)

    engine = _make_plain_engine(_FakeSession(run_queue=[]))
    start = datetime(2026, 5, 1, tzinfo=UTC)
    end = datetime(2026, 6, 1, tzinfo=UTC)

    rows = await engine._fetch_trend_daily_values("heart_rate", start, end, AnalyticalTime())

    assert rows == raw_rows
    assert calls == ["hourly", "raw"]


@pytest.mark.asyncio
async def test_run_daily_briefing_folds_recent_trends_and_correlations_into_prompt():
    """The briefing surfaces the latest persisted trend + correlation findings."""
    # run_id=1200, hr_finding=1201; then two SELECTs (trends, correlations).
    trend_rows = [
        _Row(
            id=1,
            metric="heart_rate",
            severity=None,
            structured_data={
                "metric": "heart_rate",
                "direction": "down",
                "slope": -0.5,
                "p_value": 0.01,
                "period_days": 30,
                "days_with_data": 28,
            },
            created_at=datetime(2026, 5, 1),
        )
    ]
    corr_rows = [
        _Row(
            id=2,
            metric="vital.hrv_sdnn~vital.resting_heart_rate",
            severity=None,
            structured_data={
                "metric_a": "vital.hrv_sdnn",
                "metric_b": "vital.resting_heart_rate",
                "coefficient": -0.8,
                "method": "spearman",
                "period_days": 90,
                "days_with_data": 61,
            },
            created_at=datetime(2026, 5, 1),
        )
    ]
    session = _FakeSession(run_queue=[1200, 1201], select_queue=[trend_rows, corr_rows])
    summary = PeriodSummary(
        period="daily",
        metrics={"heart_rate": {"avg_bpm": 64.0, "sample_count": 24}},
    )
    llm_mock = AsyncMock()
    llm_mock.generate_insight.return_value = InsightResult(
        narrative="All steady. Not medical advice.",
        tokens_in=5,
        tokens_out=5,
        model="ollama/llama3.1:8b",
        insight_type="daily_briefing",
    )

    engine = _make_engine(session, summary, llm_mock)
    await engine.run_daily_briefing()

    prompt = llm_mock.generate_insight.await_args.args[0]
    assert "Heart rate: trending down, on 28 days with data in the last 30" in prompt
    assert (
        "Heart rate variability (SDNN) and resting heart rate: moved in opposite directions, "
        "on 61 days with data in the last 90" in prompt
    )


@pytest.mark.asyncio
async def test_prompt_reads_each_stored_result_once_however_often_it_was_refreshed():
    def correlation(row_id: int, a: str, b: str, coefficient: float, period_days: int = 90):
        return _Row(
            id=row_id,
            metric=f"{a}~{b}",
            severity=None,
            structured_data={
                "metric_a": a,
                "metric_b": b,
                "coefficient": coefficient,
                "method": "spearman",
                "period_days": period_days,
            },
            created_at=datetime(2026, 12, 23),
        )

    hrv, rhr, steps = "vital.hrv_sdnn", "vital.resting_heart_rate", "activity.steps"
    refreshed = [correlation(9 - i, hrv, rhr, -0.8 + i / 100) for i in range(6)]
    session = _FakeSession(
        run_queue=[],
        select_queue=[
            [
                *refreshed,
                correlation(3, rhr, hrv, -0.7),
                correlation(2, steps, rhr, -0.5),
                correlation(1, hrv, rhr, -0.6, period_days=30),
            ]
        ],
    )
    engine = _make_engine(session, PeriodSummary(period="daily", metrics={}), AsyncMock())

    rows = await engine._fetch_recent_findings(session, "correlation")

    assert [row.id for row in rows] == [9, 2, 1]


@pytest.mark.asyncio
async def test_run_weekly_summary_success_writes_run_finding_and_insight():
    session = _FakeSession(run_queue=[700, 701])  # run_id=700, finding_id=701
    summary = PeriodSummary(
        period="weekly",
        metrics={
            "hrv": {
                "avg_ms": 48.0,
                "sample_count": 120,
                "baseline_avg_ms": 52.0,
                "delta_pct_vs_baseline": -7.7,
            }
        },
    )
    llm_mock = AsyncMock()
    llm_mock.generate_insight.return_value = InsightResult(
        narrative="Recovery dipped this week. Not medical advice.",
        tokens_in=60,
        tokens_out=120,
        model="ollama/llama3.1:8b",
        insight_type="weekly_summary",
    )

    config = AnalysisConfig.model_validate({"analysis": {"weekly_summary": {"enabled": True}}})
    engine = AnalysisEngine(lambda: session, llm_mock, config)
    engine.aggregator.summarize_period = AsyncMock(return_value=summary)

    run_id = await engine.run_weekly_summary()

    assert run_id == 700
    run_inserts = session.all_insert_params_for("analysis_runs")
    assert run_inserts[0]["run_type"] == "weekly_summary"
    insight_inserts = session.all_insert_params_for("analysis_insights")
    assert insight_inserts[0]["insight_type"] == "weekly_summary"
    assert insight_inserts[0]["findings_used"] == [701]
    # Week-over-baseline delta was folded into the prompt.
    prompt = llm_mock.generate_insight.await_args.args[0]
    assert "Heart rate variability (SDNN): decreased by 7.7% vs your recent baseline" in prompt
    assert "-7.7%" not in prompt
    updates = session.all_update_statements()
    assert any(
        "status = 'completed'" in sql and params.get("tokens_in") == 60 for sql, params in updates
    )


@pytest.mark.asyncio
async def test_run_weekly_summary_skips_when_no_data():
    session = _FakeSession(run_queue=[800])
    llm_mock = AsyncMock()
    config = AnalysisConfig.model_validate({"analysis": {"weekly_summary": {"enabled": True}}})
    engine = AnalysisEngine(lambda: session, llm_mock, config)
    engine.aggregator.summarize_period = AsyncMock(
        return_value=PeriodSummary(period="weekly", metrics={})
    )

    run_id = await engine.run_weekly_summary()

    assert run_id is None
    llm_mock.generate_insight.assert_not_awaited()
    updates = session.all_update_statements()
    assert any("status = 'skipped'" in sql for sql, _ in updates)


@pytest.mark.asyncio
async def test_run_daily_briefing_marks_failed_when_llm_raises():
    session = _FakeSession(run_queue=[404, 505])
    summary = PeriodSummary(
        period="daily",
        metrics={
            "heart_rate": {
                "avg_bpm": 70.0,
                "min_bpm": 60,
                "max_bpm": 130,
                "sample_count": 24,
                "baseline_avg_bpm": None,
                "delta_pct_vs_baseline": None,
            }
        },
    )
    llm_mock = AsyncMock()
    llm_mock.generate_insight.side_effect = LLMUnavailableError("ollama unreachable")

    engine = _make_engine(session, summary, llm_mock)
    with pytest.raises(LLMUnavailableError):
        await engine.run_daily_briefing()

    updates = session.all_update_statements()
    failed_update = [(sql, params) for sql, params in updates if "status = 'failed'" in sql]
    assert failed_update, "expected an UPDATE ... status = 'failed' statement"
    assert "ollama unreachable" in failed_update[0][1]["error"]
    assert session.committed is True


class _AbortedTransactionSession(_FakeSession):
    """After a database error PostgreSQL refuses every statement until rollback."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.aborted = False
        self.rolled_back = False

    async def execute(self, statement, params=None):
        if self.aborted:
            raise RuntimeError("current transaction is aborted")
        return await super().execute(statement, params)

    async def rollback(self):
        self.aborted = False
        self.rolled_back = True


@pytest.mark.asyncio
async def test_run_that_hit_a_database_error_is_still_recorded_as_failed():
    """The failed UPDATE cannot run in the aborted transaction, and the
    rollback takes the 'running' row with it: write the run again, failed."""
    session = _AbortedTransactionSession(run_queue=[8000])
    engine = _make_plain_engine(session)
    engine.anomaly_detector.detect = AsyncMock(
        return_value=[Anomaly(metric="hrv", magnitude=-3.2, direction="down", severity="alert")]
    )

    async def failing_filter(session_, anomalies):
        session_.aborted = True
        raise RuntimeError('relation "analysis_findings" does not exist')

    engine._filter_existing_anomalies = failing_filter

    with pytest.raises(RuntimeError, match="analysis_findings"):
        await engine.run_anomaly_check()

    assert session.rolled_back
    begin, rewrite = session.all_insert_params_for("analysis_runs")
    assert rewrite["id"] == 8000
    assert rewrite["run_type"] == begin["run_type"] == "anomaly_check"
    assert rewrite["started_at"] is not None
    assert "analysis_findings" in rewrite["error"]
    assert session.committed is True


# ──────────────────────────────────────────────────────────────────
#  Finding-card engine seam (P-03): the integration point where a built
#  card is persisted, and where the aggregator's keys feed the builder.
#  These guard the seam that the pure builder unit tests can't see.
# ──────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_insert_finding_card_round_trips_through_storage_serialization():
    """A card built at the engine seam survives the storage write/read cycle.

    ``_insert_finding`` → ``build_card`` → ``model_dump`` → ``json.dumps`` (what
    storage persists) → ``json.loads`` → ``model_validate`` must reconstruct an
    equal :class:`FindingCard`. A card field that can't serialize, or one a reader
    can't rebuild, goes red here — the pure builder tests never exercise this.
    """
    session = _FakeSession(run_queue=[42])
    engine = _make_plain_engine(session)
    finding = Finding(
        finding_type="summary",
        metric="vital.resting_heart_rate",
        severity="info",
        structured_data={"avg": 58.0, "delta_pct_vs_baseline": -6.4, "sample_count": 42},
    )

    finding_id = await engine._insert_finding(session, run_id=1, finding=finding)
    assert finding_id == 42

    finding_inserts = session.all_insert_params_for("analysis_findings")
    assert len(finding_inserts) == 1
    stored_card_json = finding_inserts[0]["card"]
    assert stored_card_json is not None, "a describable finding must persist a card"

    # Read-back: reconstruct the card from the exact JSON storage would write.
    reread = FindingCard.model_validate(json.loads(stored_card_json))
    original = build_card("summary", finding.metric, finding.structured_data, finding.severity)
    assert reread == original
    assert reread.metric == "vital.resting_heart_rate"
    assert reread.finding_type == "summary"
    assert reread.schema_version == FINDING_CARD_SCHEMA_VERSION


@pytest.mark.asyncio
async def test_build_summary_card_reads_real_aggregator_output_keys():
    """The summary builder reads the SAME keys ``DataAggregator.summarize_period``
    emits — ``avg`` / ``delta_pct_vs_baseline`` / ``sample_count``.

    Driven through the REAL aggregator (with a fake per-window fetcher), so
    renaming an aggregator output key silently breaks the card here rather than in
    production. A rename would strip the delta and this assertion goes red.
    """

    async def fake_window(metric_id, start, end):
        # The baseline window is the wider (earlier) span; give it a different
        # average so a non-zero delta is produced. The narrow window carries
        # enough samples to clear the delta sufficiency floor.
        if (end - start).days > 7:  # the ~30-day baseline window
            return {"avg": 60.0, "min": 50.0, "max": 70.0, "count": 120}
        return {"avg": 54.0, "min": 48.0, "max": 66.0, "count": 20}

    aggregator = DataAggregator(fake_window)
    summary = await aggregator.summarize_period(
        "daily", days=1, metrics=["vital.resting_heart_rate"]
    )
    metric = "vital.resting_heart_rate"
    assert metric in summary.metrics

    card = build_card("summary", metric, summary.metrics[metric])
    assert card is not None
    # avg + delta both surface because the aggregator keys line up with the builder.
    assert card.delta is not None
    assert card.delta.pct == pytest.approx(-10.0)  # (54 − 60) / 60 × 100
    assert card.coverage.observation_count == 20  # sample_count key honored
    assert "decreased by 10.0%" in card.claim


@pytest.mark.asyncio
async def test_weekly_summary_injects_finding_cards_into_narrator_prompt():
    """``_finding_cards_for_brief`` feeds computed cards into the weekly prompt.

    The narrator receives Brain-1's finished claim (built from the summary
    metrics), not just raw numbers — proving the card seam reaches the prompt.
    """
    session = _FakeSession(run_queue=[770, 771])  # run_id=770, finding_id=771
    summary = PeriodSummary(
        period="weekly",
        metrics={
            "vital.resting_heart_rate": {
                "avg": 58.0,
                "sample_count": 140,
                "baseline_avg": 62.0,
                "delta_pct_vs_baseline": -6.4,
            }
        },
    )
    llm_mock = AsyncMock()
    llm_mock.generate_insight.return_value = InsightResult(
        narrative="Resting HR eased this week. Not medical advice.",
        tokens_in=30,
        tokens_out=60,
        model="ollama/llama3.1:8b",
        insight_type="weekly_summary",
    )
    config = AnalysisConfig.model_validate({"analysis": {"weekly_summary": {"enabled": True}}})
    engine = AnalysisEngine(lambda: session, llm_mock, config)
    engine.aggregator.summarize_period = AsyncMock(return_value=summary)

    await engine.run_weekly_summary()

    prompt = llm_mock.generate_insight.await_args.args[0]
    # The computed summary card's claim (via _finding_cards_for_brief) is present.
    assert "Resting heart rate decreased by 6.4% vs your recent baseline" in prompt
