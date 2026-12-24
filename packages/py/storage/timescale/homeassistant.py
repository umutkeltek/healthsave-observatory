"""Timescale read model for the Home Assistant MQTT bridge."""

from __future__ import annotations

import os
from datetime import UTC, datetime
from uuid import UUID

from contracts._base import DEFAULT_OWNER_ID
from contracts.aggregation import AggregationScope
from homeassistant_mqtt.snapshot import (
    HealthSnapshot,
    MetricReadinessSnapshot,
    SourceHealthSnapshot,
    derive_room_health_state,
    int_or_none,
    round_float,
)
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.elements import TextClause

from storage.timescale.health_auto_export import day_totals_received_at
from storage.timescale.sync_readiness import build_decision_readiness
from storage.timescale.sync_receipts import sync_coverage


def _fresh_hours(name: str, default: int) -> int:
    """Freshness window (hours) for an HA read-model query, overridable via env.

    A health value older than the window reads as stale and the HA entity goes
    unavailable — correct by default. Widen only if a source syncs less often
    than the window and you'd rather surface the last value than 'unavailable'.
    """
    raw = os.getenv(name)
    if raw is None:
        return default
    try:
        parsed = int(raw)
    except ValueError:
        return default
    return parsed if parsed > 0 else default


# Defaults preserve prior behavior (aggregate latest HR 6h, per-source HR 72h).
_HR_FRESH_HOURS = _fresh_hours("HA_MQTT_HR_FRESH_HOURS", 6)
_SOURCE_HR_FRESH_HOURS = _fresh_hours("HA_MQTT_SOURCE_HR_FRESH_HOURS", 72)

# A number older than this is not shown at all: Home Assistant would present it
# as today's. A reading taken now and then counts for a week. A value that
# describes one night or one day counts until the evening after it.
_READING_FRESH_HOURS = 7 * 24
_DAY_VALUE_FRESH_HOURS = 36


def _int_or_none(value: object) -> int | None:
    try:
        return int(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def _datetime_or_none(value: object) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=UTC)
    if isinstance(value, str):
        raw = value.strip()
        if not raw:
            return None
        if raw.endswith("Z"):
            raw = raw[:-1] + "+00:00"
        try:
            parsed = datetime.fromisoformat(raw)
        except ValueError:
            return None
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)
    return None


_HOME = f"""
WITH home AS (
    SELECT max(time_zone) AS time_zone
    FROM (
        SELECT time_zone
        FROM observatory_settings
        WHERE owner_id IN (CAST(:owner_id AS UUID), '{DEFAULT_OWNER_ID}')
        ORDER BY owner_id = CAST(:owner_id AS UUID) DESC
        LIMIT 1
    ) AS saved
)"""


# ``daily_activity.date`` is the day the phone named. A phone that names no day is
# filed under the UTC date of its midnight, one day early for a home east of UTC.
# The day total it was projected from still carries the moment itself, so that names
# the day. A source that sends plain dates has no such total and its date already is
# the day. Activity rings are stored without a source, so for them any day total of
# that date counts. Until a time zone is saved, today at home may still be yesterday
# for the server: the newest of both days counts.
def _today(name: str, column: str, metric_id: str) -> str:
    return f"""{_HOME}, {name} AS (
    SELECT stored.source_id, stored.{column}, COALESCE(total.day, stored.date) AS day
    FROM daily_activity AS stored
    CROSS JOIN home
    LEFT JOIN LATERAL (
        SELECT max(COALESCE(
                   day_total_date(interval_start, provenance),
                   ((interval_start + interval '12 hours')
                    AT TIME ZONE COALESCE(home.time_zone, 'UTC'))::date)) AS day
        FROM canonical_observations
        WHERE {{OWNER}} AND metric_id = '{metric_id}' AND status = 'active'
          AND aggregation_scope = '{AggregationScope.OWNER_ALL_SOURCE_DAY_TOTAL}'
          AND interval_start >= now() - interval '4 days'
          AND (stored.source_id IS NULL
               OR provenance ->> 'source_plugin_id' = stored.source_id)
          AND COALESCE(day_total_date(interval_start, provenance),
                       (interval_start AT TIME ZONE 'UTC')::date) = stored.date
    ) AS total ON TRUE
    WHERE stored.{{OWNER}} AND stored.{column} IS NOT NULL
      AND stored.date >= current_date - 2
      AND COALESCE(total.day, stored.date)
          >= COALESCE((now() AT TIME ZONE home.time_zone)::date, current_date - 1)
)
"""


_STEPS_TODAY = _today("steps_today", "steps", "activity.steps")
_ENERGY_TODAY = _today("energy_today", "active_calories", "activity.active_energy")

# Finished nights, by the rules of the Sleep page: pieces of one source less than
# four hours apart are one sleep, and under an hour asleep is not a night. A sleep
# belongs to the evening it began; one that began after today's noon (a nap, or
# tonight still running) is not last night. The longest sleep of an evening counts;
# one of more than 16 hours is an error of its app and counts only when it is alone.
_NIGHTS = f"""{_HOME}, stored AS (
    SELECT source_id, device_id, start_time, end_time, total_duration_ms, awake_ms,
           max(end_time) OVER (
               PARTITION BY source_id, device_id ORDER BY start_time, end_time DESC
               ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING
           ) AS earlier_end
    FROM sleep_sessions
    WHERE {{OWNER}} AND status = 'active' AND total_duration_ms IS NOT NULL
      AND start_time > now() - interval '7 days'
), pieces AS (
    SELECT *, count(*) FILTER (
               WHERE earlier_end IS NULL OR start_time >= earlier_end + interval '4 hours'
           ) OVER (PARTITION BY source_id, device_id ORDER BY start_time, end_time DESC) AS sleep
    FROM stored
    WHERE earlier_end IS NULL OR end_time > earlier_end
), sleeps AS (
    SELECT source_id,
           ((min(start_time) AT TIME ZONE COALESCE(max(time_zone), 'UTC'))
            - interval '12 hours')::date AS evening,
           max(end_time) AS woke,
           sum(total_duration_ms) AS asleep_ms,
           sum(COALESCE(awake_ms, 0)) AS awake_ms
    FROM pieces CROSS JOIN home
    GROUP BY source_id, device_id, sleep
    HAVING sum(total_duration_ms) >= 3600000
), nights AS (
    SELECT source_id, evening, asleep_ms, awake_ms
    FROM (
        SELECT *, row_number() OVER (
                   PARTITION BY source_id, evening ORDER BY asleep_ms > 57600000, asleep_ms DESC
               ) AS place
        FROM sleeps
    ) AS placed
    CROSS JOIN home
    WHERE place = 1 AND woke > now() - interval '{_DAY_VALUE_FRESH_HOURS} hours'
      AND evening < COALESCE((now() AT TIME ZONE time_zone)::date, current_date + 1)
)
"""


class TimescaleHealthSnapshotRepository:
    """Read-only TimescaleDB queries for current HA sensor values.

    Every query is scoped to ONE owner (``owner_id``, default: the default
    owner that the ``.env`` admin key maps to). On an Observatory that also
    holds participants (migration 029) the bridge must never publish another
    person's rows to the operator's Home Assistant. Metric tables carry a
    NOT NULL ``owner_id``; receipts written before migration 024 carry a NULL
    owner that belongs to the default owner (same rule as ``sync_receipts``).
    """

    def __init__(self, owner_id: UUID = DEFAULT_OWNER_ID) -> None:
        self._owner_id = owner_id

    @property
    def owner_id(self) -> UUID:
        return self._owner_id

    def _text(self, sql: str, fresh_hours: int = 0) -> TextClause:
        """``text()`` with the owner scope filled in and ``:owner_id`` bound.

        ``{FRESH}`` is the oldest moment that counts. It stands in the text and is
        not bound: only then does the plan leave the older weeks alone, instead of
        locking all of history every minute.
        """

        if self._owner_id == DEFAULT_OWNER_ID:
            receipt = "(owner_id = CAST(:owner_id AS UUID) OR owner_id IS NULL)"
        else:
            receipt = "owner_id = CAST(:owner_id AS UUID)"
        sql = (
            sql.replace("{FRESH}", f"now() - interval '{fresh_hours} hours'")
            .replace("{STEPS_TODAY}", _STEPS_TODAY)
            .replace("{ENERGY_TODAY}", _ENERGY_TODAY)
            .replace("{NIGHTS}", _NIGHTS)
            .replace("{OWNER_RECEIPT}", receipt)
            .replace("{OWNER}", "owner_id = CAST(:owner_id AS UUID)")
        )
        statement = text(sql)
        if ":owner_id" in sql:
            statement = statement.bindparams(owner_id=str(self._owner_id))
        return statement

    async def _latest_quantity_value(
        self, session: AsyncSession, metric_name: str, fresh_hours: int
    ) -> object:
        return (
            await session.execute(
                self._text(
                    """
                    SELECT value
                    FROM quantity_samples
                    WHERE {OWNER} AND metric_name = :metric_name
                      AND time > {FRESH}
                    ORDER BY time DESC
                    LIMIT 1
                    """,
                    fresh_hours,
                ),
                {"metric_name": metric_name},
            )
        ).scalar_one_or_none()

    async def fetch_snapshot(self, session: AsyncSession) -> HealthSnapshot:
        collected_at = datetime.now(UTC)

        heart_rate = int_or_none(
            (
                await session.execute(
                    self._text(
                        """
                        SELECT bpm
                        FROM heart_rate
                        WHERE {OWNER} AND time > {FRESH}
                          AND status = 'active'
                        ORDER BY time DESC
                        LIMIT 1
                        """,
                        _HR_FRESH_HOURS,
                    ),
                )
            ).scalar_one_or_none()
        )
        resting_heart_rate_raw = await session.execute(
            self._text(
                """
                    SELECT bpm
                    FROM heart_rate
                    WHERE {OWNER} AND context = 'resting'
                      AND status = 'active'
                      AND time > {FRESH}
                    ORDER BY time DESC
                    LIMIT 1
                    """,
                _READING_FRESH_HOURS,
            ),
        )
        resting_heart_rate_value = resting_heart_rate_raw.scalar_one_or_none()
        if resting_heart_rate_value is None:
            resting_heart_rate_value = await self._latest_quantity_value(
                session, "resting_heart_rate", _READING_FRESH_HOURS
            )
        resting_heart_rate = int_or_none(resting_heart_rate_value)
        hrv_7d_avg = round_float(
            (
                await session.execute(
                    self._text(
                        """
                        SELECT AVG(value_ms)
                        FROM hrv
                        WHERE {OWNER} AND time >= now() - interval '7 days'
                          AND status = 'active'
                        """
                    )
                )
            ).scalar_one_or_none(),
            1,
        )
        hrv = round_float(
            (
                await session.execute(
                    self._text(
                        """
                        SELECT value_ms
                        FROM hrv
                        WHERE {OWNER} AND status = 'active'
                          AND time > {FRESH}
                        ORDER BY time DESC
                        LIMIT 1
                        """,
                        _READING_FRESH_HOURS,
                    ),
                )
            ).scalar_one_or_none(),
            1,
        )
        steps_today = int_or_none(
            (
                await session.execute(
                    self._text(
                        """
                        {STEPS_TODAY}
                        SELECT max(steps)
                        FROM steps_today
                        WHERE day = (SELECT max(day) FROM steps_today)
                        """
                    )
                )
            ).scalar_one_or_none()
        )
        steps_today_synced_at = (
            await session.execute(
                self._text(
                    """
                    SELECT received_at
                    FROM healthsave_sync_receipts
                    WHERE {OWNER_RECEIPT} AND metric = 'step_count'
                      AND status = 'processed'
                      AND records_received > 0
                    ORDER BY received_at DESC
                    LIMIT 1
                    """
                )
            )
        ).scalar_one_or_none()
        received = await day_totals_received_at(session, self._owner_id)
        if "step_count" in received:
            steps_today_synced_at = received["step_count"]
        active_calories = int_or_none(
            (
                await session.execute(
                    self._text(
                        """
                        {ENERGY_TODAY}
                        SELECT max(active_calories)
                        FROM energy_today
                        WHERE day = (SELECT max(day) FROM energy_today)
                        """
                    )
                )
            ).scalar_one_or_none()
        )
        last_sleep_hours = round_float(
            (
                await session.execute(
                    self._text(
                        """
                        {NIGHTS}
                        SELECT asleep_ms / 3600000.0
                        FROM nights
                        ORDER BY evening DESC, asleep_ms > 57600000, asleep_ms DESC
                        LIMIT 1
                        """
                    )
                )
            ).scalar_one_or_none(),
            2,
        )
        sleep_efficiency_raw = await session.execute(
            self._text(
                """
                    {NIGHTS}
                    SELECT asleep_ms::float / (asleep_ms + awake_ms) * 100.0
                    FROM nights
                    ORDER BY evening DESC, asleep_ms > 57600000, asleep_ms DESC
                    LIMIT 1
                    """
            )
        )
        sleep_efficiency_value = sleep_efficiency_raw.scalar_one_or_none()
        if sleep_efficiency_value is None:
            sleep_efficiency_value = await self._latest_quantity_value(
                session, "sleep_efficiency_percentage", _DAY_VALUE_FRESH_HOURS
            )
        sleep_efficiency = round_float(sleep_efficiency_value, 1)
        blood_oxygen = round_float(
            (
                await session.execute(
                    self._text(
                        """
                        SELECT spo2_pct
                        FROM blood_oxygen
                        WHERE {OWNER} AND status = 'active'
                          AND time > {FRESH}
                        ORDER BY time DESC
                        LIMIT 1
                        """,
                        _READING_FRESH_HOURS,
                    ),
                )
            ).scalar_one_or_none(),
            1,
        )
        recovery_score_raw = await session.execute(
            self._text(
                """
                    SELECT score
                    FROM recovery
                    WHERE {OWNER} AND time > {FRESH}
                    ORDER BY time DESC
                    LIMIT 1
                    """,
                _DAY_VALUE_FRESH_HOURS,
            ),
        )
        recovery_score_value = recovery_score_raw.scalar_one_or_none()
        if recovery_score_value is None:
            recovery_score_value = await self._latest_quantity_value(
                session, "recovery_score", _DAY_VALUE_FRESH_HOURS
            )
        recovery_score = int_or_none(recovery_score_value)
        strain = round_float(
            await self._latest_quantity_value(session, "strain", _DAY_VALUE_FRESH_HOURS), 1
        )
        source_model = (
            await session.execute(
                self._text(
                    """
                    WITH recent_sources AS (
                        SELECT source_id, max(time) AS observed_at
                        FROM hrv
                        WHERE {OWNER} AND time >= now() - interval '7 days'
                          AND status = 'active'
                        GROUP BY source_id
                        UNION ALL
                        SELECT source_id, max(time) AS observed_at
                        FROM blood_oxygen
                        WHERE {OWNER} AND time >= now() - interval '7 days'
                          AND status = 'active'
                        GROUP BY source_id
                        UNION ALL
                        SELECT source_id, max(start_time) AS observed_at
                        FROM sleep_sessions
                        WHERE {OWNER} AND start_time >= now() - interval '7 days'
                          AND status = 'active'
                        GROUP BY source_id
                        UNION ALL
                        SELECT source_id, max(date::timestamptz) AS observed_at
                        FROM daily_activity
                        WHERE {OWNER} AND date >= current_date - interval '7 days'
                        GROUP BY source_id
                    ),
                    ranked AS (
                        SELECT
                            CASE
                                WHEN lower(source_id) LIKE '%apple%watch%' THEN 'Apple Watch'
                                WHEN lower(source_id) LIKE '%whoop%' THEN 'WHOOP'
                                WHEN lower(source_id) LIKE '%zepp%'
                                  OR lower(source_id) LIKE '%amazfit%' THEN 'Amazfit / Zepp'
                                ELSE source_id
                            END AS label,
                            max(observed_at) AS observed_at
                        FROM recent_sources
                        WHERE source_id IS NOT NULL
                          AND btrim(source_id) <> ''
                        GROUP BY label
                        ORDER BY observed_at DESC
                        LIMIT 3
                    )
                    SELECT string_agg(label, ' + ' ORDER BY observed_at DESC)
                    FROM ranked
                    """
                )
            )
        ).scalar_one_or_none() or "HealthSave"
        medication_table_exists = (
            await session.execute(
                self._text("SELECT to_regclass('public.medication_dose_events') IS NOT NULL")
            )
        ).scalar_one_or_none()
        latest_medication_status = None
        if medication_table_exists:
            latest_medication_status = (
                await session.execute(
                    self._text(
                        """
                        SELECT status
                        FROM medication_dose_events
                        WHERE {OWNER}
                        ORDER BY coalesce(scheduled_time, time) DESC, time DESC
                        LIMIT 1
                        """
                    )
                )
            ).scalar_one_or_none()
        metric_readiness = (
            await self._metric_readiness(session, received) if medication_table_exists else {}
        )

        snapshot = HealthSnapshot(
            collected_at=collected_at,
            heart_rate=heart_rate,
            hrv_7d_avg=hrv_7d_avg,
            steps_today=steps_today,
            steps_today_synced_at=steps_today_synced_at,
            last_sleep_hours=last_sleep_hours,
            source_model=str(source_model),
            room_health_state=None,
            hrv=hrv,
            steps=steps_today,
            active_calories=active_calories,
            blood_oxygen=blood_oxygen,
            recovery_score=recovery_score,
            sleep_duration=last_sleep_hours,
            sleep_efficiency=sleep_efficiency,
            resting_heart_rate=resting_heart_rate,
            strain=strain,
            latest_medication_status=latest_medication_status,
            metric_readiness=metric_readiness,
        )
        return HealthSnapshot(
            collected_at=snapshot.collected_at,
            heart_rate=snapshot.heart_rate,
            hrv_7d_avg=snapshot.hrv_7d_avg,
            steps_today=snapshot.steps_today,
            steps_today_synced_at=snapshot.steps_today_synced_at,
            last_sleep_hours=snapshot.last_sleep_hours,
            source_model=snapshot.source_model,
            room_health_state=derive_room_health_state(snapshot),
            hrv=snapshot.hrv,
            steps=snapshot.steps,
            active_calories=snapshot.active_calories,
            blood_oxygen=snapshot.blood_oxygen,
            recovery_score=snapshot.recovery_score,
            sleep_duration=snapshot.sleep_duration,
            sleep_efficiency=snapshot.sleep_efficiency,
            resting_heart_rate=snapshot.resting_heart_rate,
            strain=snapshot.strain,
            latest_medication_status=snapshot.latest_medication_status,
            metric_readiness=snapshot.metric_readiness,
        )

    async def _metric_readiness(
        self, session: AsyncSession, received: dict[str, datetime]
    ) -> dict[str, MetricReadinessSnapshot]:
        coverage = await sync_coverage(session, owner_id=self._owner_id)
        rows = coverage.get("decision_readiness", {}).get("per_metric", [])
        if received:
            # A day total carries the day's midnight: only its arrival says how
            # fresh it is. The receipts describe HealthSave's older days here.
            described = [
                {
                    **row,
                    "newest_receipt_at": received[row["metric"]],
                    "receipt_sample_window": {},
                    "batches_seen": 1,
                    "batches_processed": 1,
                    "batches_failed": 0,
                    "freshness_state": "fresh",
                }
                if row["metric"] in received
                else row
                for row in coverage["metrics"]
            ]
            rows = build_decision_readiness(described)["per_metric"]
        readiness: dict[str, MetricReadinessSnapshot] = {}
        for row in rows:
            metric = str(row.get("metric") or "")
            if not metric or row.get("status") == "missing":
                continue
            readiness[metric] = MetricReadinessSnapshot(
                metric=metric,
                window_key=str(row.get("window_key") or "latest"),
                ready=bool(row.get("ready")),
                status=str(row.get("status") or "unknown"),
                freshness_seconds=_int_or_none(row.get("freshness_seconds")),
                observed_at=_datetime_or_none(row.get("observed_at")),
                receipt_at=_datetime_or_none(row.get("receipt_at")),
                materialized_at=_datetime_or_none(row.get("materialized_at")),
                reason=row.get("reason"),
            )
        return readiness

    async def fetch_snapshots_by_source(self, session: AsyncSession) -> list[SourceHealthSnapshot]:
        """Per-``source_id`` latest values across all primary metrics.

        Migration 009 widened ``daily_activity`` and ``sleep_sessions``
        with ``source_id``; this method now queries all four sources of
        truth (heart_rate, hrv, daily_activity, sleep_sessions) and
        merges them per source.

        A snapshot is emitted for every ``source_id`` that has at
        least one recent row across any of the four metrics. Sources
        with no recent data do not appear — the bridge therefore only
        advertises HA sub-devices for actively-publishing sources, no
        stale ghost entities.

        Rows whose ``source_id`` is NULL or empty get bucketed under
        the slug ``"unknown"`` so a single sentinel sub-device collects
        legacy / uncategorized data instead of fragmenting it.
        """
        collected_at = datetime.now(UTC)

        # Latest heart_rate per source within 72h. Wider than the aggregate's
        # "latest sample" because a multi-device user doesn't sync every source
        # daily — a watch synced ~1-2 days ago is still a live source for the HA
        # "<source> available" sensors, not a ghost.
        hr_rows = (
            await session.execute(
                self._text(
                    """
                    SELECT DISTINCT ON (source_id) source_id, bpm
                    FROM heart_rate
                    WHERE {OWNER} AND time > {FRESH}
                      AND status = 'active'
                    ORDER BY source_id, time DESC
                    """,
                    _SOURCE_HR_FRESH_HOURS,
                ),
            )
        ).all()

        # Latest hrv per source within 7d.
        hrv_rows = (
            await session.execute(
                self._text(
                    """
                    SELECT DISTINCT ON (source_id) source_id, value_ms
                    FROM hrv
                    WHERE {OWNER} AND time > now() - interval '7 days'
                      AND status = 'active'
                    ORDER BY source_id, time DESC
                    """
                )
            )
        ).all()

        # Today's steps per source.
        steps_rows = (
            await session.execute(
                self._text(
                    """
                    {STEPS_TODAY}
                    SELECT DISTINCT ON (source_id) source_id, steps
                    FROM steps_today
                    ORDER BY source_id, day DESC, steps DESC
                    """
                )
            )
        ).all()

        # Last night per source.
        sleep_rows = (
            await session.execute(
                self._text(
                    """
                    {NIGHTS}
                    SELECT DISTINCT ON (source_id) source_id, asleep_ms
                    FROM nights
                    ORDER BY source_id, evening DESC, asleep_ms DESC
                    """
                )
            )
        ).all()

        # Merge by source_id. None/empty source_id collapses to one
        # 'unknown' bucket across all four passes.
        per_source: dict[str, dict[str, object]] = {}
        unknown_key = "_unknown_source_"

        for source_id, bpm in hr_rows:
            key = source_id if source_id else unknown_key
            per_source.setdefault(key, {"source_id": source_id or ""})
            per_source[key]["heart_rate"] = int_or_none(bpm)

        for source_id, value_ms in hrv_rows:
            key = source_id if source_id else unknown_key
            per_source.setdefault(key, {"source_id": source_id or ""})
            per_source[key]["hrv_latest_ms"] = round_float(value_ms, 1)

        for source_id, steps in steps_rows:
            key = source_id if source_id else unknown_key
            per_source.setdefault(key, {"source_id": source_id or ""})
            per_source[key]["steps_today"] = int_or_none(steps)

        for source_id, duration_ms in sleep_rows:
            key = source_id if source_id else unknown_key
            per_source.setdefault(key, {"source_id": source_id or ""})
            per_source[key]["last_sleep_hours"] = round_float(
                duration_ms / 3_600_000 if duration_ms is not None else None, 2
            )

        snapshots: list[SourceHealthSnapshot] = []
        for entry in per_source.values():
            snapshots.append(
                SourceHealthSnapshot(
                    collected_at=collected_at,
                    source_id=str(entry.get("source_id", "")),
                    heart_rate=entry.get("heart_rate"),  # type: ignore[arg-type]
                    hrv_latest_ms=entry.get("hrv_latest_ms"),  # type: ignore[arg-type]
                    steps_today=entry.get("steps_today"),  # type: ignore[arg-type]
                    last_sleep_hours=entry.get("last_sleep_hours"),  # type: ignore[arg-type]
                )
            )
        # Deterministic order so tests + log lines are stable.
        snapshots.sort(key=lambda s: s.slug)
        return snapshots
