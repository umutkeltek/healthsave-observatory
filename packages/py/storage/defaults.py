"""Production storage adapter selection.

Application routes import ports plus this module. Concrete TimescaleDB
repositories stay behind this seam so route modules can be tested with fakes
without importing adapter packages directly.
"""

from __future__ import annotations

from storage.ports import (
    AgentRepository,
    BriefingRepository,
    DailyBucketQuery,
    ExperimentRepository,
    ExportRepository,
    HabitTestRepository,
    MessageRepository,
    ObservationRepository,
    ObservatorySettingsReader,
    ReadinessRepository,
    SyncReceiptRepository,
    TimeSeriesQueryService,
)
from storage.timescale.agents import default_repository as _agent_repository
from storage.timescale.analysis import default_readiness_repository as _readiness_repository
from storage.timescale.briefings import default_repository as _briefing_repository
from storage.timescale.experiments import default_repository as _experiment_repository
from storage.timescale.export import default_export_repository as _export_repository
from storage.timescale.habit_tests import default_repository as _habit_test_repository
from storage.timescale.messages import default_repository as _message_repository
from storage.timescale.observations import CanonicalObservationRepository
from storage.timescale.observatory_settings import default_repository as _observatory_settings
from storage.timescale.observatory_settings import saved_analytical_time
from storage.timescale.sync_receipts import default_repository as _sync_receipt_repository

_time_series_query_service = CanonicalObservationRepository()


def agent_repository() -> AgentRepository:
    return _agent_repository


def briefing_repository() -> BriefingRepository:
    return _briefing_repository


def export_repository() -> ExportRepository:
    return _export_repository


def experiment_repository() -> ExperimentRepository:
    return _experiment_repository


def habit_test_repository() -> HabitTestRepository:
    return _habit_test_repository


def message_repository() -> MessageRepository:
    return _message_repository


def observation_repository() -> ObservationRepository:
    return _time_series_query_service


def readiness_repository() -> ReadinessRepository:
    return _readiness_repository


def sync_receipt_repository() -> SyncReceiptRepository:
    return _sync_receipt_repository


def time_series_query_service() -> TimeSeriesQueryService:
    return _time_series_query_service


def daily_bucket_query() -> DailyBucketQuery:
    return _time_series_query_service


def observatory_settings_reader() -> ObservatorySettingsReader:
    return _observatory_settings


__all__ = [
    "agent_repository",
    "briefing_repository",
    "daily_bucket_query",
    "export_repository",
    "experiment_repository",
    "habit_test_repository",
    "message_repository",
    "observation_repository",
    "observatory_settings_reader",
    "readiness_repository",
    "saved_analytical_time",
    "sync_receipt_repository",
    "time_series_query_service",
]
