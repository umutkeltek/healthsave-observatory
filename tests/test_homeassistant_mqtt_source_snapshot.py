"""Tests for the per-source snapshot reader.

The reader is pure SQL + a small Python merge — tests inject a fake
``AsyncSession`` that returns canned per-metric rows. No DB needed.

Covered behaviours:

  * ``source_slug`` normalizes punctuation, whitespace, empties.
  * Each ``source_id`` that appears in HR or HRV becomes one
    :class:`SourceHealthSnapshot`.
  * Sources that appear in only one metric still emit a snapshot,
    with ``None`` for the missing one.
  * Rows with NULL / empty ``source_id`` get bucketed under
    ``slug == "unknown"`` rather than fragmenting into multiple empty
    sub-devices.
  * Output is sorted by slug so call sites + logs are deterministic.
"""

from __future__ import annotations

import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "packages" / "py"))

from homeassistant_mqtt.snapshot import (  # noqa: E402
    SourceHealthSnapshot,
    source_slug,
)
from storage.timescale.homeassistant import (  # noqa: E402
    TimescaleHealthSnapshotRepository,
)

# ─── source_slug ───────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("Apple Watch", "apple_watch"),
        ("Alex's iPhone", "alex_s_iphone"),
        ("Whoop", "whoop"),
        ("HealthSave  (cycle avg)", "healthsave_cycle_avg"),
        ("APPLE WATCH", "apple_watch"),
        ("  trailing  ", "trailing"),
        ("___only_underscores___", "only_underscores"),
        ("123-numeric-456", "123_numeric_456"),
    ],
)
def test_source_slug_normalizes_to_topic_safe_id(raw: str, expected: str) -> None:
    assert source_slug(raw) == expected


@pytest.mark.parametrize("raw", [None, "", "   ", "!!!", "____"])
def test_source_slug_falls_back_to_unknown_for_empty_input(raw) -> None:
    assert source_slug(raw) == "unknown"


def test_source_snapshot_slug_property_uses_source_slug() -> None:
    from datetime import UTC, datetime

    snap = SourceHealthSnapshot(
        collected_at=datetime(2026, 5, 22, tzinfo=UTC),
        source_id="Apple Watch",
        heart_rate=72,
        hrv_latest_ms=64.3,
    )
    assert snap.slug == "apple_watch"


# ─── fetch_snapshots_by_source ────────────────────────────────────────


class _FakeResult:
    def __init__(self, rows: list[tuple[Any, ...]]) -> None:
        self._rows = rows

    def all(self) -> list[tuple[Any, ...]]:
        return self._rows

    def mappings(self):
        return self

    def scalar_one_or_none(self) -> Any:
        if not self._rows:
            return None
        row = self._rows[0]
        return row[0] if row else None


class _FakeSession:
    """Returns canned rows based on a substring match in the SQL."""

    def __init__(
        self,
        *,
        hr_rows: list[tuple] | None = None,
        hrv_rows: list[tuple] | None = None,
        steps_rows: list[tuple] | None = None,
        sleep_rows: list[tuple] | None = None,
        receipt_rows: list[tuple] | None = None,
        quantity_values: dict[str, Any] | None = None,
        medication_status: str | None = None,
        medication_table_exists: bool = True,
        source_model: str | None = "HealthSave",
    ) -> None:
        self._hr = hr_rows or []
        self._hrv = hrv_rows or []
        self._steps = steps_rows or []
        self._sleep = sleep_rows or []
        self._receipts = receipt_rows or []
        self._quantity_values = quantity_values or {}
        self._medication_status = medication_status
        self._medication_table_exists = medication_table_exists
        self._source_model = source_model
        self.executed_queries: list[str] = []

    async def execute(self, statement, params: dict[str, Any] | None = None) -> _FakeResult:
        sql = str(statement)
        self.executed_queries.append(sql)
        if "WITH recent_sources" in sql:
            return _FakeResult([(self._source_model,)] if self._source_model is not None else [])
        if "captured_at" in sql:
            return _FakeResult([])
        if "FROM quantity_samples" in sql:
            if params and (metric_name := params.get("metric_name")) in self._quantity_values:
                return _FakeResult([(self._quantity_values[metric_name],)])
            for metric_name, value in self._quantity_values.items():
                if f"metric_name = '{metric_name}'" in sql:
                    return _FakeResult([(value,)])
            return _FakeResult([])
        if "FROM heart_rate" in sql:
            return _FakeResult(self._hr)
        if "FROM hrv" in sql:
            return _FakeResult(self._hrv)
        if "FROM daily_activity" in sql:
            if "max(steps)" in sql.lower():
                values = [row[-1] for row in self._steps if row and row[-1] is not None]
                return _FakeResult([(max(values),)] if values else [])
            return _FakeResult(self._steps)
        if "healthsave_sync_receipts" in sql:
            return _FakeResult(self._receipts)
        if "FROM sleep_sessions" in sql:
            return _FakeResult(self._sleep)
        if "FROM recovery" in sql:
            return _FakeResult([])
        if "FROM blood_oxygen" in sql:
            return _FakeResult([])
        if "to_regclass('public.medication_dose_events')" in sql:
            return _FakeResult([(self._medication_table_exists,)])
        if "FROM medication_dose_events" in sql:
            return _FakeResult(
                [(self._medication_status,)] if self._medication_status is not None else []
            )
        raise AssertionError(f"unexpected SQL: {sql}")


@pytest.mark.asyncio
async def test_fetch_snapshots_by_source_returns_one_per_source() -> None:
    session = _FakeSession(
        hr_rows=[("Apple Watch", 72), ("Whoop", 68)],
        hrv_rows=[("Apple Watch", 64.31), ("Whoop", 58.92)],
    )
    repo = TimescaleHealthSnapshotRepository()
    snapshots = await repo.fetch_snapshots_by_source(session)

    assert {s.slug for s in snapshots} == {"apple_watch", "whoop"}
    by_slug = {s.slug: s for s in snapshots}
    assert by_slug["apple_watch"].heart_rate == 72
    assert by_slug["apple_watch"].hrv_latest_ms == 64.3
    assert by_slug["whoop"].heart_rate == 68
    assert by_slug["whoop"].hrv_latest_ms == 58.9


@pytest.mark.asyncio
async def test_fetch_snapshots_by_source_handles_partial_data_per_source() -> None:
    """A source that reports only HR (not HRV) still gets a snapshot —
    with hrv_latest_ms=None. Mirrors reality: an iPhone might log HR
    without HRV, a body-comp scale might log neither.
    """
    session = _FakeSession(
        hr_rows=[("iPhone", 84)],
        hrv_rows=[("Whoop", 55.0)],
    )
    repo = TimescaleHealthSnapshotRepository()
    snapshots = await repo.fetch_snapshots_by_source(session)

    by_slug = {s.slug: s for s in snapshots}
    assert by_slug["iphone"].heart_rate == 84
    assert by_slug["iphone"].hrv_latest_ms is None
    assert by_slug["whoop"].heart_rate is None
    assert by_slug["whoop"].hrv_latest_ms == 55.0


@pytest.mark.asyncio
async def test_fetch_snapshots_by_source_buckets_null_source_under_unknown() -> None:
    """NULL/empty source_id collapses to a single 'unknown' sub-device
    so legacy rows do not fragment into empty entities.
    """
    session = _FakeSession(
        hr_rows=[(None, 70), ("", 72)],
        hrv_rows=[(None, 50.0)],
    )
    repo = TimescaleHealthSnapshotRepository()
    snapshots = await repo.fetch_snapshots_by_source(session)

    # Exactly one snapshot, bucketed under "unknown".
    unknown = [s for s in snapshots if s.slug == "unknown"]
    assert len(unknown) == 1
    # Either NULL or "" HR row got picked up — the merge collapses both.
    assert unknown[0].heart_rate in (70, 72)
    assert unknown[0].hrv_latest_ms == 50.0


@pytest.mark.asyncio
async def test_fetch_snapshots_by_source_returns_empty_when_no_recent_data() -> None:
    session = _FakeSession(hr_rows=[], hrv_rows=[])
    repo = TimescaleHealthSnapshotRepository()
    snapshots = await repo.fetch_snapshots_by_source(session)
    assert snapshots == []


@pytest.mark.asyncio
async def test_fetch_snapshots_by_source_returns_results_sorted_by_slug() -> None:
    session = _FakeSession(
        hr_rows=[("Whoop", 68), ("Apple Watch", 72), ("iPhone", 84)],
        hrv_rows=[],
    )
    repo = TimescaleHealthSnapshotRepository()
    snapshots = await repo.fetch_snapshots_by_source(session)

    assert [s.slug for s in snapshots] == ["apple_watch", "iphone", "whoop"]


# ─── steps + sleep per source (P5-c.3 extensions) ───────────────────


@pytest.mark.asyncio
async def test_fetch_snapshots_by_source_merges_steps_today_per_source() -> None:
    """daily_activity rows for today + source_id propagate into
    the per-source snapshot's steps_today field.
    """
    session = _FakeSession(
        hr_rows=[("Apple Watch", 72)],
        hrv_rows=[],
        steps_rows=[("Apple Watch", 8421), ("iPhone", 1200)],
        sleep_rows=[],
    )
    repo = TimescaleHealthSnapshotRepository()
    snapshots = await repo.fetch_snapshots_by_source(session)
    by_slug = {s.slug: s for s in snapshots}

    assert by_slug["apple_watch"].steps_today == 8421
    assert by_slug["apple_watch"].heart_rate == 72
    # A source that only has steps still gets a snapshot.
    assert by_slug["iphone"].steps_today == 1200
    assert by_slug["iphone"].heart_rate is None


@pytest.mark.asyncio
async def test_fetch_snapshot_uses_highest_steps_today_across_sources() -> None:
    """Aggregate HA steps should not pick an arbitrary lower device row."""
    session = _FakeSession(
        hr_rows=[],
        hrv_rows=[],
        steps_rows=[(1200,), (10_432,)],
        sleep_rows=[],
    )

    repo = TimescaleHealthSnapshotRepository()
    snapshot = await repo.fetch_snapshot(session)

    assert snapshot.steps_today == 10_432


@pytest.mark.asyncio
async def test_fetch_snapshot_exposes_step_count_receipt_freshness() -> None:
    synced_at = datetime(2026, 7, 1, 19, 18, tzinfo=UTC)
    session = _FakeSession(
        hr_rows=[],
        hrv_rows=[],
        steps_rows=[(10_432,)],
        receipt_rows=[(synced_at,)],
        sleep_rows=[],
    )

    repo = TimescaleHealthSnapshotRepository()
    snapshot = await repo.fetch_snapshot(session)

    assert snapshot.steps_today == 10_432
    assert snapshot.steps_today_synced_at == synced_at


@pytest.mark.asyncio
async def test_fetch_snapshots_by_source_merges_last_sleep_hours_per_source() -> None:
    """sleep_sessions per source, total_duration_ms -> hours rounded
    to 2 dp on the snapshot.
    """
    session = _FakeSession(
        hr_rows=[],
        hrv_rows=[],
        steps_rows=[],
        sleep_rows=[
            ("Apple Watch", 27_000_000),  # 7.5h
            ("Whoop", 25_200_000),  # 7.0h
        ],
    )
    repo = TimescaleHealthSnapshotRepository()
    snapshots = await repo.fetch_snapshots_by_source(session)
    by_slug = {s.slug: s for s in snapshots}

    assert by_slug["apple_watch"].last_sleep_hours == 7.5
    assert by_slug["whoop"].last_sleep_hours == 7.0


@pytest.mark.asyncio
async def test_fetch_snapshots_by_source_full_merge_across_all_four_metrics() -> None:
    """One source with rows in every table -> a fully-populated
    SourceHealthSnapshot. This is the happy path the rewritten bridge
    will publish per HA sub-device.
    """
    session = _FakeSession(
        hr_rows=[("Apple Watch", 72)],
        hrv_rows=[("Apple Watch", 64.3)],
        steps_rows=[("Apple Watch", 8421)],
        sleep_rows=[("Apple Watch", 27_000_000)],
    )
    repo = TimescaleHealthSnapshotRepository()
    [snap] = await repo.fetch_snapshots_by_source(session)

    assert snap.slug == "apple_watch"
    assert snap.heart_rate == 72
    assert snap.hrv_latest_ms == 64.3
    assert snap.steps_today == 8421
    assert snap.last_sleep_hours == 7.5


@pytest.mark.asyncio
async def test_fetch_snapshots_by_source_null_source_buckets_steps_and_sleep_too() -> None:
    """NULL source on aggregate tables collapses into the same
    'unknown' bucket as NULL on HR/HRV — proves the migration-009
    rollout for pre-009 rows stays clean (those rows have NULL
    source_id by construction).
    """
    session = _FakeSession(
        hr_rows=[],
        hrv_rows=[],
        steps_rows=[(None, 5000)],
        sleep_rows=[(None, 25_200_000)],
    )
    repo = TimescaleHealthSnapshotRepository()
    [snap] = await repo.fetch_snapshots_by_source(session)

    assert snap.slug == "unknown"
    assert snap.steps_today == 5000
    assert snap.last_sleep_hours == 7.0


@pytest.mark.asyncio
async def test_fetch_snapshot_uses_quantity_samples_for_whoop_provider_aggregates() -> None:
    """Whoop recovery aggregates are normalized to quantity_samples.

    Home Assistant should follow the same public path as Grafana, instead of
    depending only on the legacy ``recovery`` table shape.
    """
    session = _FakeSession(
        quantity_values={
            "recovery_score": 82.0,
            "resting_heart_rate": 57.0,
            "sleep_efficiency_percentage": 91.4,
            "strain": 10.6,
        }
    )
    repo = TimescaleHealthSnapshotRepository()

    snapshot = await repo.fetch_snapshot(session)

    assert snapshot.recovery_score == 82
    assert snapshot.resting_heart_rate == 57
    assert snapshot.sleep_efficiency == 91.4
    assert snapshot.strain == 10.6


@pytest.mark.asyncio
async def test_fetch_snapshot_requires_recent_aggregate_heart_rate() -> None:
    """The aggregate HA heart-rate sensor should not relabel stale rows as live.

    The bridge republishes snapshots every minute, so the aggregate HR query needs
    its own freshness gate. Otherwise Home Assistant sees a fresh MQTT event whose
    value came from days-old wearable data.
    """

    session = _FakeSession(hr_rows=[])
    repo = TimescaleHealthSnapshotRepository()

    snapshot = await repo.fetch_snapshot(session)

    assert snapshot.heart_rate is None
    # The aggregate HR freshness gate is preserved but now parameterized (env-configurable
    # HA_MQTT_HR_FRESH_HOURS, default 6h) so stale rows are never relabeled as live.
    assert any(
        "FROM heart_rate" in query and "time > now() - interval '6 hours'" in query
        for query in session.executed_queries
    )


@pytest.mark.asyncio
async def test_fetch_snapshot_uses_recent_source_labels_not_registered_devices() -> None:
    session = _FakeSession(source_model="Apple Watch + WHOOP + Amazfit / Zepp")
    repo = TimescaleHealthSnapshotRepository()

    snapshot = await repo.fetch_snapshot(session)

    assert snapshot.source_model == "Apple Watch + WHOOP + Amazfit / Zepp"
    assert any("WITH recent_sources" in query for query in session.executed_queries)
    assert not any("FROM devices" in query for query in session.executed_queries)


@pytest.mark.asyncio
async def test_fetch_snapshot_includes_latest_medication_status() -> None:
    session = _FakeSession(medication_status="not_interacted")
    repo = TimescaleHealthSnapshotRepository()

    snapshot = await repo.fetch_snapshot(session)

    assert snapshot.latest_medication_status == "not_interacted"
    assert any(
        "to_regclass('public.medication_dose_events')" in query
        for query in session.executed_queries
    )
    assert any("FROM medication_dose_events" in query for query in session.executed_queries)


@pytest.mark.asyncio
async def test_fetch_snapshot_skips_missing_medication_table() -> None:
    session = _FakeSession(medication_status="not_interacted", medication_table_exists=False)
    repo = TimescaleHealthSnapshotRepository()

    snapshot = await repo.fetch_snapshot(session)

    assert snapshot.latest_medication_status is None
    assert any(
        "to_regclass('public.medication_dose_events')" in query
        for query in session.executed_queries
    )
    assert not any("FROM medication_dose_events" in query for query in session.executed_queries)
