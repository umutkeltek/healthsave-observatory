"""The day a row of ``daily_activity`` belongs to.

A phone that names no day (HealthSave up to 1.7.2) is filed under the UTC date of its
midnight, one day early for a home east of UTC. The day total the row was projected from
still carries that midnight, so the readers take the day from there. A midnight at noon UTC
or later is one east of London: its day is the next date. Before noon it is the date itself,
except in New Zealand in summer and on some islands: when it is midnight in the saved zone of
the home, the date there counts. A row without such a total (rings of a day without steps, or
a day the updated app has sent again) moves with the row before it. The stored rows stay as
they are. A total that names its day, and a source that sends plain dates, are filed right
already.
"""

from __future__ import annotations

from contracts._base import DEFAULT_OWNER_ID, DEFAULT_WORKSPACE_ID
from contracts.aggregation import AggregationScope
from normalization.fusion import HEALTHKIT_STATISTICS_ORIGIN_KEY
from normalization.identity import APPLE_HEALTHKIT_PLUGIN

_OWNER = "CAST(:owner_id AS uuid)"

# What ``daily_activity`` calls the iPhone app. Its rings are stored without a source.
_IPHONE = "apple-health-healthsave"

_ZONE = (
    "COALESCE((SELECT time_zone FROM observatory_settings "
    f"WHERE owner_id IN ({_OWNER}, '{DEFAULT_OWNER_ID}') "
    f"ORDER BY owner_id = {_OWNER} DESC LIMIT 1), 'UTC')"
)

# The UTC date of a midnight, and the day that begins with it where the phone was.
_UTC_DATE = "(interval_start AT TIME ZONE 'UTC')::date"
_DAY_OF_THE_PHONE = (
    f"{_UTC_DATE} + ((interval_start AT TIME ZONE 'UTC')::time >= '12:00' "
    f"OR (interval_start AT TIME ZONE {_ZONE}) = {_UTC_DATE} + 1)::int"
)

# Every day total of an iPhone comes in under this one stream. Its index leads to the few
# totals of a day without reading the thousands of single readings beside them.
_STREAM = (
    "(SELECT id FROM source_device_streams "
    f"WHERE owner_id = {_OWNER} AND source_plugin_id = '{APPLE_HEALTHKIT_PLUGIN}' "
    f"AND origin_key = '{HEALTHKIT_STATISTICS_ORIGIN_KEY}')"
)

_COLUMNS = (
    "steps",
    "distance_m",
    "floors_climbed",
    "active_calories",
    "total_calories",
    "active_minutes",
    "stand_hours",
    "avg_hr",
    "max_hr",
    "source_id",
)

# A row moved by one day can meet the row that a newer version of the app has filed under
# that day. They are one day: the value filed under its own date counts, the other one only
# fills what is missing.
_ONE_ROW_A_DAY = ", ".join(
    f"(array_agg({column} ORDER BY filed DESC) FILTER (WHERE {column} IS NOT NULL))[1] AS {column}"
    for column in _COLUMNS
)


def _rows(first: str = "", last: str = "") -> str:
    """The stored rows with ``filed``, their stored date, and ``day``, the day they are.

    ``first`` and ``last``, dates as SQL, are the stored dates to read.
    """
    of_rows = (f" AND stored.date >= {first}" if first else "") + (
        f" AND stored.date <= {last}" if last else ""
    )
    of_totals = (
        f" AND interval_start >= ({first} - 1)::timestamp AT TIME ZONE 'UTC'" if first else ""
    ) + (f" AND interval_start < ({last} + 1)::timestamp AT TIME ZONE 'UTC'" if last else "")
    return (
        "(SELECT stored.*, stored.date AS filed, COALESCE(total.day, stored.date) AS day "
        "FROM daily_activity AS stored LEFT JOIN ("
        "SELECT filed, (array_agg(day ORDER BY rank, day DESC))[1] AS day FROM ("
        "SELECT day_total_date(interval_start, provenance) AS named, "
        f"{_UTC_DATE} AS utc, {_DAY_OF_THE_PHONE} AS local "
        "FROM canonical_observations "
        f"WHERE owner_id = {_OWNER} AND workspace_id = '{DEFAULT_WORKSPACE_ID}' "
        f"AND stream_id = {_STREAM} AND status = 'active' AND metric_id LIKE 'activity.%' "
        f"AND aggregation_scope = '{AggregationScope.OWNER_ALL_SOURCE_DAY_TOTAL}'{of_totals}"
        ") AS totals CROSS JOIN LATERAL (VALUES (named, named, 1), "
        "(CASE WHEN named IS NULL THEN utc END, local, 2), "
        "(CASE WHEN named IS NULL AND local > utc THEN local END, local + 1, 3)"
        ") AS places (filed, day, rank) GROUP BY filed) AS total "
        f"ON total.filed = stored.date AND COALESCE(stored.source_id, '{_IPHONE}') = '{_IPHONE}' "
        f"WHERE stored.owner_id = {_OWNER}{of_rows}) AS filed_rows"
    )


def activity_by_day(*, since: str = "", until: str = "") -> str:
    """``daily_activity`` with one row per device and day, each under its right day.

    ``since`` and ``until`` name the bound dates of the reader, to read no more rows.
    """
    rows = _rows(
        f"(CAST(:{since} AS date) - 1)" if since else "", f"CAST(:{until} AS date)" if until else ""
    )
    return (
        f"(SELECT day AS date, device_id, owner_id, {_ONE_ROW_A_DAY} "
        f"FROM {rows} GROUP BY day, device_id, owner_id) AS by_day"
    )


# The first and the last day alone. Only the rows at both ends can hold them, so ten years
# of rows in between are not looked at.
_FIRST = f"(SELECT min(date) FROM daily_activity WHERE owner_id = {_OWNER})"
_LAST = f"(SELECT max(date) FROM daily_activity WHERE owner_id = {_OWNER})"
LAST_ACTIVITY_DAY = f"SELECT max(day)::text FROM {_rows(_LAST, _LAST)} WHERE day IS NOT NULL"
ACTIVITY_COUNT_AND_DAYS = (
    f"SELECT (SELECT count(*) FROM daily_activity WHERE owner_id = {_OWNER}), "
    f"(SELECT min(day)::text FROM {_rows(_FIRST, _FIRST)}), "
    f"max(day)::text FROM {_rows(_LAST, _LAST)} WHERE day IS NOT NULL"
)
