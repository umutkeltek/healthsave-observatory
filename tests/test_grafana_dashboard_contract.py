"""Grafana dashboards should query the public datahub schema, not legacy private tables."""

from __future__ import annotations

import json
import re
from pathlib import Path

import yaml
from storage.timescale.activity_days import activity_by_day

ROOT = Path(__file__).resolve().parents[1]
DASHBOARDS = ROOT / "deploy" / "grafana" / "dashboards"
PUBLIC_OVERVIEW = DASHBOARDS.parent / "public" / "apple-health-observatory.json"


def _raw_sql() -> list[tuple[str, str]]:
    queries: list[tuple[str, str]] = []

    def walk(file_name: str, node) -> None:
        if isinstance(node, dict):
            raw = node.get("rawSql")
            if isinstance(raw, str):
                queries.append((file_name, raw))
            for value in node.values():
                walk(file_name, value)
        elif isinstance(node, list):
            for value in node:
                walk(file_name, value)

    for path in sorted([*DASHBOARDS.glob("*.json"), PUBLIC_OVERVIEW]):
        walk(path.name, json.loads(path.read_text()))
    return queries


def _dashboard(file_name: str) -> dict:
    return json.loads((DASHBOARDS / file_name).read_text())


def _panel_sql(file_name: str, title: str) -> str:
    dashboard = _dashboard(file_name)
    for panel in dashboard["panels"]:
        if panel.get("title") == title:
            targets = panel.get("targets", [])
            return "\n".join(target.get("rawSql", "") for target in targets)
    raise AssertionError(f"panel not found: {file_name} / {title}")


def _panel(file_name: str, title: str) -> dict:
    dashboard = _dashboard(file_name)
    for panel in dashboard["panels"]:
        if panel.get("title") == title:
            return panel
    raise AssertionError(f"panel not found: {file_name} / {title}")


PERSONAL_TABLE = re.compile(
    r"\b(?:FROM|JOIN) (?:heart_rate|hrv|blood_oxygen|body_temperature|quantity_samples"
    r"|daily_activity|sleep_sessions|sleep_stages|workouts)\b"
)
PRIMARY_PERSON = "00000000-0000-0000-0000-000000000001"

# The rows of ``daily_activity`` for one person, each under the day it belongs to.
BY_DAY = (
    activity_by_day().removesuffix(" AS by_day").replace("CAST(:owner_id AS uuid)", "'$person'")
)


def test_every_board_takes_the_day_of_an_activity_from_the_rule_of_the_export():
    today = {"Avg Daily Steps (30d)", "Avg Active Minutes (30d)", "Steps Today"}
    boards = [
        (panel["title"], target["rawSql"])
        for path in sorted(DASHBOARDS.glob("*.json"))
        for panel in _dashboard(path.name)["panels"]
        for target in panel.get("targets", [])
        if "FROM daily_activity" in target.get("rawSql", "")
    ]
    raw = {title for title, sql in boards if "FROM daily_activity" in sql.replace(BY_DAY, "")}

    assert len(boards) == 14
    assert raw == today | {"Records Ingested"}


def test_every_bundled_query_reads_one_person():
    for file_name, sql in _raw_sql():
        sql = sql.replace(BY_DAY, "daily_activity")
        if file_name == PUBLIC_OVERVIEW.name:
            continue
        filters = re.findall(r"(?:WHERE|AND) (?:\w+\.)?owner_id = '\$person'", sql)
        assert len(filters) == len(PERSONAL_TABLE.findall(sql)) > 0, (file_name, sql)
        rest = sql.replace(f"owner_id IN ('$person', '{PRIMARY_PERSON}')", "")
        assert PRIMARY_PERSON not in rest, (file_name, sql)


def test_every_bundled_dashboard_begins_with_the_same_list_of_people():
    people = [
        _dashboard(path.name)["templating"]["list"][0] for path in sorted(DASHBOARDS.glob("*.json"))
    ]

    assert len(people) == 6
    assert all(person == people[0] for person in people)
    assert people[0]["name"] == "person"
    assert people[0]["multi"] is people[0]["includeAll"] is False
    assert people[0]["current"]["value"] == PRIMARY_PERSON


def test_dashboards_do_not_query_legacy_personal_stack_columns():
    forbidden = (
        "sleep_efficiency_pct",
        "sleep_performance_pct",
        "ss.is_nap",
        "daily_activity\nWHERE $__timeFilter(date) AND device_id IN ($device) AND strain",
        "Owner''s Apple Watch",
    )

    offenders = [
        (file_name, term, sql) for file_name, sql in _raw_sql() for term in forbidden if term in sql
    ]

    assert offenders == []


def test_heart_rate_dashboard_uses_bpm_column_not_legacy_value_column():
    offenders = [
        (file_name, sql)
        for file_name, sql in _raw_sql()
        if "FROM heart_rate" in sql and "avg(value)" in sql
    ]

    assert offenders == []


def test_grafana_service_receives_db_password_for_datasource_provisioning():
    compose = yaml.safe_load((ROOT / "docker-compose.yml").read_text())
    grafana_env = compose["services"]["grafana"]["environment"]

    # SECURITY-005: the password is now required (no `changeme` default).
    expected = "${DB_PASSWORD:?DB_PASSWORD must be set (see .env.example)}"
    assert grafana_env["DB_PASSWORD"] == expected


def test_whoop_dashboards_use_the_normalized_public_metric_paths():
    """Whoop plugin output is normalized into quantity_samples plus
    dedicated HRV / SpO2 / temperature tables, not the legacy-style
    recovery table used by the private personal stack.
    """
    insights_queries = [sql for file_name, sql in _raw_sql() if file_name == "insights.json"]

    assert all(
        "FROM recovery" not in sql and "JOIN recovery" not in sql for sql in insights_queries
    )


def test_whoop_dashboard_metric_coverage_matches_plugin_output():
    raw = "\n".join(sql for _, sql in _raw_sql())

    for metric_name in (
        "recovery_score",
        "resting_heart_rate",
        "strain",
        "sleep_duration_hours",
        "sleep_efficiency_percentage",
        "sleep_respiratory_rate",
    ):
        assert metric_name in raw


def test_sleep_duration_dashboard_uses_single_best_source_per_day():
    sql = _panel_sql("sleep.json", "Sleep Duration Trend")

    assert "FROM sleep_sessions" in sql
    assert "row_number() OVER (PARTITION BY time" in sql
    assert "LEAST(hours, 16)" in sql
    assert "FROM sleep_stages" not in sql


def test_sleep_stat_cards_do_not_sum_overlapping_stage_sources():
    panels = (
        "Avg Sleep Duration (7d)",
        "Avg Deep Sleep (7d)",
        "Avg REM Sleep (7d)",
        "Sleep Efficiency (7d)",
    )

    for title in panels:
        sql = _panel_sql("sleep.json", title)
        assert "FROM sleep_sessions" in sql
        assert "row_number() OVER (PARTITION BY time" in sql
        assert "FROM sleep_stages" not in sql


def test_overview_sleep_duration_uses_single_best_source_per_day():
    sql = _panel_sql("healthsave-overview.json", "Sleep Duration (14 Days)")

    assert "FROM sleep_sessions" in sql
    assert "row_number() OVER (PARTITION BY time" in sql
    assert "LEAST(hours, 16)" in sql
    assert "FROM sleep_stages" not in sql


def test_overview_latest_hr_stat_does_not_show_stale_all_time_value():
    sql = _panel_sql("healthsave-overview.json", "Latest HR")

    assert "FROM heart_rate" in sql
    assert "time >= now() - interval '24 hours'" in sql
    assert "COALESCE" not in sql


def test_heart_resting_panels_use_healthsave_resting_metric():
    for title in ("Latest Resting HR", "Resting Heart Rate Trend"):
        sql = _panel_sql("heart.json", title)

        assert "FROM quantity_samples" in sql
        assert "metric_name='resting_heart_rate'" in sql
        assert "context='resting'" not in sql


def test_today_stat_cards_show_today_at_home_and_not_yesterday():
    overview_sql = _panel_sql("healthsave-overview.json", "Steps Today")
    activity_sql = _panel_sql("activity.json", "Stand Hours Today")

    for sql in (overview_sql, activity_sql):
        assert "FROM observatory_settings" in sql
        assert "::date, current_date - 1)" in sql
    assert "steps IS NOT NULL" in overview_sql
    assert "ORDER BY day DESC, steps DESC LIMIT 1" in overview_sql
    assert "ORDER BY date DESC LIMIT 1" in activity_sql


def test_overview_daily_steps_ignores_null_duplicate_daily_rows():
    sql = _panel_sql("healthsave-overview.json", "Daily Steps (14 Days)")

    assert "steps IS NOT NULL" in sql
    assert "max(steps)" in sql
    assert "GROUP BY date" in sql
    assert "COALESCE(steps, 0)" not in sql


def test_a_day_with_two_rows_is_one_day_on_every_board():
    """`daily_activity` has one row per day and source: a day shows its largest value."""
    columns = "steps|active_calories|active_minutes|distance_m|floors_climbed"
    apart = "JOIN devices d ON d.id = da.device_id"
    offenders = [
        (file_name, sql)
        for file_name, sql in (
            (name, sql.replace(BY_DAY, "daily_activity")) for name, sql in _raw_sql()
        )
        if "FROM daily_activity" in sql
        and apart not in sql
        and re.search(rf"\b(?:{columns})\b", sql)
        and not re.search(rf"max\((?:{columns})\)|ORDER BY day DESC, steps DESC LIMIT 1", sql)
    ]
    assert offenders == []

    package = (ROOT / "integrations/home-assistant/healthsave-package.yaml").read_text()
    assert "max(steps)" in package
    for table in ("heart_rate", "hrv", "sleep_sessions"):
        assert re.search(rf"FROM {table}\s+WHERE status = 'active'", package), table


def test_insights_respiratory_stat_uses_all_public_respiration_paths():
    sql = _panel_sql("insights.json", "Avg Respiratory Rate")

    assert "FROM sleep_sessions" in sql
    assert "sleep_respiratory_rate" in sql
    assert "'respiratory_rate'" in sql


def test_sleep_stage_timeline_does_not_turn_durations_into_states():
    sql = _panel_sql("sleep.json", "Sleep Stages Timeline")

    assert "SELECT time, stage" in sql
    assert "duration_ms" not in sql
    assert "duration_min" not in sql


def test_pie_panels_return_metric_value_shape_for_grafana():
    for file_name, title in (
        ("sleep.json", "Sleep Stage Distribution"),
        ("workouts.json", "Workout Type Distribution"),
        ("workouts.json", "Workouts by Device"),
    ):
        sql = _panel_sql(file_name, title)
        reduce_options = _panel(file_name, title)["options"]["reduceOptions"]

        assert " AS metric" in sql
        assert " AS value" in sql
        assert reduce_options["values"] is True
        assert reduce_options["fields"] == "/^value$/"


def test_raw_heart_rate_panels_bucket_dense_year_ranges():
    for title in ("Heart Rate Timeline", "HR Heatmap by Hour"):
        sql = _panel_sql("heart.json", title)

        assert "time_bucket('1 hour', time)" in sql
        assert "avg(bpm)" in sql
        assert "GROUP BY 1" in sql


def test_public_dashboard_selects_its_postgresql_datasource_at_import():
    raw = PUBLIC_OVERVIEW.read_text()
    dashboard = json.loads(raw)
    (datasource_input,) = dashboard["__inputs"]
    plugin = "grafana-postgresql-datasource"
    assert datasource_input["type"] == "datasource"
    assert datasource_input["pluginId"] == plugin
    assert any(
        requirement["type"] == "datasource" and requirement["id"] == plugin
        for requirement in dashboard["__requires"]
    )
    assert dashboard["id"] is None
    provisioned = _dashboard("healthsave-overview.json")
    assert provisioned["panels"][0]["datasource"]["uid"] not in raw

    selected_datasource = {"type": plugin, "uid": "${" + datasource_input["name"] + "}"}
    assert dashboard["panels"]
    for panel in dashboard["panels"]:
        assert panel["datasource"] == selected_datasource
        assert panel["targets"]
        for target in panel["targets"]:
            assert target["datasource"] == selected_datasource
            assert target["rawSql"]


def test_public_dashboard_queries_follow_the_selected_time_range():
    dashboard = json.loads(PUBLIC_OVERVIEW.read_text())
    assert dashboard["timezone"] == "utc"
    for panel in dashboard["panels"]:
        for target in panel["targets"]:
            sql = target["rawSql"]
            uses_time_filter = "$__timeFilter(" in sql
            uses_date_bounds = "$__timeFrom()" in sql and "$__timeTo()" in sql
            assert uses_time_filter or uses_date_bounds, panel["title"]
            assert "current_date" not in sql.lower(), panel["title"]
            assert "now()" not in sql.lower(), panel["title"]
