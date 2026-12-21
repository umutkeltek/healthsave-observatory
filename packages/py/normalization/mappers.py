"""Metric → table mapping configuration.

Pure data: ``DEDICATED_TABLES`` declares which incoming metric names map to
first-class tables (with column renames + transforms), ``ACTIVITY_FIELDS``
maps activity-summary inputs to ``daily_activity`` columns, and
``DAILY_ACTIVITY_QUANTITY_FIELDS`` lists the quantity batches that should be
folded into ``daily_activity`` rather than the catch-all ``quantity_samples``
table.

ARCH-001: this config drives the storage writers, so it lives below the storage
layer; the API layer + plugins reach it via the ``server.ingestion.mappers``
re-export shim.
"""

from normalization.parsers import normalize_blood_oxygen, to_float, to_int


def to_day_total_float(value) -> float | None:
    """A day total as a float, or None when it cannot be one.

    A day total is a sum of HealthKit samples, so it is never negative or
    non-finite. Such a value is unusable, and storing it would overwrite the
    day's real total (L-233, 2026-12-21: steps went from 6000 to -5).
    """
    numeric = to_float(value)
    return numeric if numeric is not None and numeric >= 0 else None


def to_day_total_int(value) -> int | None:
    numeric = to_day_total_float(value)
    return int(numeric) if numeric is not None else None


# Metrics that map to dedicated tables with specific column mappings
DEDICATED_TABLES = {
    "heart_rate": {
        "table": "heart_rate",
        "columns": {"date": "time", "qty": "bpm", "source": "source_id"},
        "transforms": {"bpm": to_int},
        "conflict": ["time", "device_id"],
    },
    "heart_rate_variability": {
        "table": "hrv",
        "columns": {"date": "time", "qty": "value_ms", "source": "source_id"},
        "transforms": {"value_ms": to_float},
        "defaults": {"algorithm": "sdnn"},
        "conflict": ["time", "device_id"],
    },
    "blood_oxygen": {
        "table": "blood_oxygen",
        "columns": {"date": "time", "qty": "spo2_pct", "source": "source_id"},
        "transforms": {"spo2_pct": normalize_blood_oxygen},
        "conflict": ["time", "device_id"],
    },
    "oxygen_saturation": {
        "table": "blood_oxygen",
        "columns": {"date": "time", "qty": "spo2_pct", "source": "source_id"},
        "transforms": {"spo2_pct": normalize_blood_oxygen},
        "conflict": ["time", "device_id"],
    },
    "body_temperature": {
        "table": "body_temperature",
        "columns": {"date": "time", "qty": "temp_celsius", "source": "source_id"},
        "transforms": {"temp_celsius": to_float},
        "conflict": ["time", "device_id"],
    },
    "wrist_temperature": {
        "table": "body_temperature",
        "columns": {"date": "time", "qty": "temp_celsius", "source": "source_id"},
        "transforms": {"temp_celsius": to_float},
        "conflict": ["time", "device_id"],
    },
}

# Activity summary fields → daily_activity columns
ACTIVITY_FIELDS = {
    "steps": "steps",
    "distance": "distance_m",
    "flights_climbed": "floors_climbed",
    "active_energy": "active_calories",
    "activeEnergyBurned": "active_calories",
    "basal_energy": "total_calories",
    "exercise_minutes": "active_minutes",
    "appleExerciseTime": "active_minutes",
    "stand_hours": "stand_hours",
    "appleStandHours": "stand_hours",
}

# HealthSave sends many activity totals as quantity batches rather than as
# `activity_summaries`; keep Grafana-facing daily totals populated.
DAILY_ACTIVITY_QUANTITY_FIELDS = {
    "step_count": ("steps", to_day_total_int),
    "distance_walking_running": ("distance_m", to_day_total_float),
    "flights_climbed": ("floors_climbed", to_day_total_int),
    "active_energy_burned": ("active_calories", to_day_total_float),
    "basal_energy_burned": ("total_calories", to_day_total_float),
    "apple_exercise_time": ("active_minutes", to_day_total_int),
}
