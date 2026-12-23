"""What the server reads from a Health Auto Export request. No database.

Made-up values in the shapes the app's public help describes.
"""

from __future__ import annotations

import sys
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "packages" / "py"))

from contracts.analytical_time import AnalyticalTime, analytical_day, day_total_day  # noqa: E402
from normalization import mapped_apple_wire_metrics  # noqa: E402
from normalization.apple import apple_wire_metric  # noqa: E402
from normalization.health_auto_export import (  # noqa: E402
    BodyError,
    convert,
    count_rows,
    map_body,
    metric_for,
    without_routes,
)

UTC_SERVER = AnalyticalTime("UTC", 240)


def metric(name, units, *rows):
    return {"name": name, "units": units, "data": list(rows)}


def body(*metrics, **more):
    return {"data": {"metrics": list(metrics), "workouts": [], **more}}


def at(when, qty, **more):
    return {"date": f"2026-11-{when} +0300", "qty": qty, **more}


def read(payload, grouping=None, config=UTC_SERVER):
    return map_body(payload, grouping=grouping, config=config)


def only(payload, grouping=None, config=UTC_SERVER):
    mapped = read(payload, grouping, config)
    assert mapped.left_out == []
    assert len(mapped.rows) == 1
    return mapped.rows[0]


def reasons(mapped):
    return {item["name"]: item["reason"] for item in mapped.left_out}


# ── days, hours and single records ─────────────────────────────────


def test_rows_at_midnight_without_a_header_are_day_totals():
    row = only(body(metric("step_count", "count", at("03 00:00:00", 9000))))
    assert (row.wire, row.kind, row.day) == ("step_count", "day", date(2026, 11, 3))
    assert row.start.astimezone(UTC) == datetime(2026, 11, 2, 21, tzinfo=UTC)


@pytest.mark.parametrize(
    ("header", "kind"),
    [("hours", "hour"), ("Hours", "hour"), ("minutes", "minute"), ("none", "sample")],
)
def test_a_midnight_hour_is_never_a_day_when_the_app_says_so(header, kind):
    row = only(body(metric("step_count", "count", at("03 00:00:00", 40))), header)
    assert row.kind == kind


def test_hours_are_known_from_the_times_when_no_header_comes():
    mapped = read(
        body(metric("step_count", "count", at("03 00:00:00", 40), at("03 01:00:00", 900)))
    )
    assert [row.kind for row in mapped.rows] == ["hour", "hour"]
    assert mapped.rows[1].end - mapped.rows[1].start == timedelta(hours=1)


def test_one_metric_with_hours_tells_the_grouping_of_the_others():
    mapped = read(
        body(
            metric("step_count", "count", at("03 09:00:00", 900)),
            metric("flights_climbed", "count", at("03 00:00:00", 1)),
        )
    )
    assert {row.kind for row in mapped.rows} == {"hour"}


def test_a_short_record_that_starts_at_midnight_is_not_a_day():
    row = only(
        body(metric("step_count", "count", at("03 00:00:00", 12, end="2026-11-03 00:04:00 +0300")))
    )
    assert row.kind == "sample"
    assert row.end - row.start == timedelta(minutes=4)


@pytest.mark.parametrize("header", ["weeks", "months", "years"])
def test_week_month_and_year_totals_are_left_out_by_name(header):
    mapped = read(body(metric("step_count", "count", at("02 00:00:00", 60000))), header)
    assert mapped.rows == []
    assert "Time Grouping" in reasons(mapped)["step_count"]


def test_week_totals_are_seen_without_a_header():
    mapped = read(
        body(metric("step_count", "count", at("02 00:00:00", 60000), at("09 00:00:00", 61000)))
    )
    assert mapped.rows == []


def test_the_identity_of_a_total_does_not_hold_the_value_or_the_device_text():
    noon = only(body(metric("step_count", "count", at("03 00:00:00", 1, source="Watch"))))
    night = only(body(metric("step_count", "count", at("03 00:00:00", 9, source="Watch|Phone"))))
    assert noon.uid == night.uid


def test_two_rows_for_one_day_keep_the_larger_and_say_so():
    mapped = read(
        body(metric("step_count", "count", at("03 00:00:00", 800), at("03 00:00:00", 500)))
    )
    assert [row.sample["qty"] for row in mapped.rows] == [800]
    assert mapped.left_out[0]["count"] == 1


@pytest.mark.parametrize("offset", ["+0300", "-0800", "+1300", "-1100"])
@pytest.mark.parametrize("boundary", [0, 240])
@pytest.mark.parametrize("name", ["heart_rate_variability", "resting_heart_rate", "step_count"])
def test_a_days_value_lands_on_its_date(offset, boundary, name):
    config = AnalyticalTime("UTC", boundary)
    units = {"heart_rate_variability": "ms", "step_count": "count"}.get(name, "count/min")
    row = only(
        body(metric(name, units, {"date": f"2026-11-03 00:00:00 {offset}", "qty": 50})),
        "days",
        config,
    )
    if name == "step_count":
        if offset != "+1300":  # past twelve hours the saved home zone must be right
            assert day_total_day(row.start, config) == date(2026, 11, 3)
        return
    read_by = AnalyticalTime("UTC", 0) if name == "resting_heart_rate" else config
    assert analytical_day(row.start, read_by) == date(2026, 11, 3)


# ── units ──────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("name", "units", "sent", "wire", "stored"),
    [
        ("active_energy", "kJ", 418.4, "active_energy_burned", 100),
        ("walking_running_distance", "mi", 2, "distance_walking_running", 3218.688),
        ("walking_running_distance", "km", 7.4, "distance_walking_running", 7400),
        ("weight_body_mass", "lb", 160, "body_mass", 72.574779),
        ("height", "cm", 178, "height", 1.78),
        ("body_temperature", "degF", 98.6, "body_temperature", 37),
        ("blood_glucose", "mmol/L", 5.5, "blood_glucose", 99.0858),
        ("blood_glucose", "mg/dL", 99, "blood_glucose", 99),
        ("blood_oxygen_saturation", "%", 0.97, "blood_oxygen", 97),
        ("blood_oxygen_saturation", "%", 97, "blood_oxygen", 97),
        ("walking_asymmetry_percentage", "%", 0.8, "walking_asymmetry", 0.8),
        ("dietary_water", "fl_oz_us", 10, "dietary_water", 295.735296),
        ("carbohydrates", "g", 40, "dietary_carbohydrates", 40),
        ("vo2_max", "ml/(kg·min)", 41, "vo2_max", 41),
        ("cycling_speed", "km/hr", 36, "cycling_speed", 10),
    ],
)
def test_values_arrive_in_our_unit(name, units, sent, wire, stored):
    row = only(body(metric(name, units, at("03 08:30:15", sent))), "none")
    assert row.wire == wire
    assert row.sample["qty"] == pytest.approx(stored, abs=1e-5)


def test_every_metric_we_store_can_be_read_in_its_own_unit():
    for wire in mapped_apple_wire_metrics():
        definition = apple_wire_metric(wire)
        if definition.value_type == "quantity":
            assert metric_for(wire) is not None
            unit = definition.canonical_unit or ""
            assert convert(1.0, unit, unit) == 1.0, (wire, unit)


def test_an_unknown_unit_or_metric_is_left_out_and_named():
    mapped = read(
        body(
            metric("vitamin_a", "IU", at("03 08:00:00", 900)),
            metric("moon_phase", "count", at("03 08:00:00", 1), at("03 09:00:00", 1)),
            metric("step_count", "", at("03 08:00:00", 5)),
            metric("heart_rate", "count/min", {"date": "2026-11-03 08:00:00 +0300", "Avg": 71}),
        )
    )
    assert [row.wire for row in mapped.rows] == ["heart_rate"]
    assert "IU" in reasons(mapped)["vitamin_a"]
    assert "no unit" in reasons(mapped)["step_count"]
    assert {"name": "moon_phase", "count": 2}.items() <= next(
        item for item in mapped.left_out if item["name"] == "moon_phase"
    ).items()


@pytest.mark.parametrize(
    "row",
    [
        {"date": "2026-11-03 08:00:00", "qty": 5},
        {"date": "yesterday", "qty": 5},
        {"date": "2026-11-03 08:00:00 +0300"},
        {"date": "2026-11-03 08:00:00 +0300", "qty": "many"},
        {"date": "2026-11-03 08:00:00 +0300", "qty": -5},
        {"date": "2026-11-03 08:00:00 +0300", "qty": True},
        7,
    ],
)
def test_one_bad_row_never_costs_the_good_ones(row):
    mapped = read(body(metric("step_count", "count", row, at("03 09:00:00", 5))))
    assert len(mapped.rows) == 1
    assert mapped.left_out[0]["count"] == 1


# ── special shapes ─────────────────────────────────────────────────


def test_heart_rate_keeps_the_average():
    row = only(
        body(
            metric(
                "heart_rate",
                "count/min",
                {"date": "2026-11-03 08:30:00 +0300", "Min": 60, "Avg": 72.5, "Max": 90},
            )
        )
    )
    assert (row.sample["qty"], row.kind) == (72.5, "minute")


def test_blood_pressure_becomes_two_readings():
    mapped = read(
        body(
            metric(
                "blood_pressure",
                "mmHg",
                {"date": "2026-11-03 08:30:00 +0300", "systolic": 121, "diastolic": 79},
                {"date": "2026-11-03 09:30:00 +0300", "systolic": 121},
            )
        )
    )
    assert {row.wire: row.sample["qty"] for row in mapped.rows} == {
        "blood_pressure_systolic": 121,
        "blood_pressure_diastolic": 79,
    }
    assert mapped.left_out[0]["count"] == 1


def test_glucose_keeps_the_value_and_says_the_meal_time_is_not_kept():
    mapped = read(
        body(metric("blood_glucose", "mg/dL", at("03 08:30:15", 101, mealTime="Before Meal")))
    )
    assert mapped.rows[0].sample["qty"] == 101
    assert "blood_glucose: mealTime" in reasons(mapped)


NIGHT = {
    "date": "2026-11-03 00:00:00 +0300",
    "totalSleep": 7.5,
    "asleep": 0.5,
    "core": 3.5,
    "deep": 1.5,
    "rem": 2.0,
    "awake": 0.25,
    "inBed": 8.0,
    "sleepStart": "2026-11-02 23:00:00 +0300",
    "sleepEnd": "2026-11-03 06:45:00 +0300",
    "inBedStart": "2026-11-02 22:45:00 +0300",
    "inBedEnd": "2026-11-03 06:45:00 +0300",
}


def lengths(rows):
    total = {}
    for row in rows:
        stage = row.sample["value"]
        total[stage] = total.get(stage, 0) + (row.end - row.start).total_seconds() / 3600
    return total


def test_a_night_of_sums_keeps_every_length():
    mapped = read(body(metric("sleep_analysis", "hr", NIGHT)), "days")
    assert mapped.left_out == []
    assert lengths(mapped.rows) == pytest.approx(
        {"Deep": 1.5, "Core": 3.5, "REM": 2.0, "Asleep": 0.5, "Awake": 0.25, "In Bed": 8.0}
    )
    asleep = [row for row in mapped.rows if row.sample["value"] != "In Bed"]
    assert min(row.start for row in asleep).isoformat() == "2026-11-02T23:00:00+03:00"
    assert max(row.end for row in asleep).isoformat() == "2026-11-03T06:45:00+03:00"
    ordered = sorted(asleep, key=lambda row: row.start)
    assert all(a.end <= b.start for a, b in zip(ordered, ordered[1:], strict=False))


@pytest.mark.parametrize(
    "change",
    [
        {"core": 0, "deep": 0, "rem": 0, "totalSleep": 7.5, "asleep": 7.5},
        {"sleepEnd": "2026-11-03 05:00:00 +0300"},
        {"sleepEnd": "2026-11-03 15:00:00 +0300"},
    ],
)
def test_the_hours_asleep_stay_right_when_the_ends_do_not_fit(change):
    mapped = read(body(metric("sleep_analysis", "hr", {**NIGHT, **change})))
    total = lengths(mapped.rows)
    asleep = sum(hours for stage, hours in total.items() if stage not in ("Awake", "In Bed"))
    assert asleep == pytest.approx(7.5)


def test_a_night_without_its_ends_is_left_out():
    night = {key: value for key, value in NIGHT.items() if key != "sleepStart"}
    mapped = read(body(metric("sleep_analysis", "hr", night)))
    assert mapped.rows == []
    assert mapped.left_out[0]["name"] == "sleep_analysis"


def test_single_sleep_stages_keep_their_times():
    stages = [
        {
            "startDate": "2026-11-02 23:00:00 +0300",
            "endDate": "2026-11-02 23:40:00 +0300",
            "qty": 0.667,
            "value": value,
            "source": "Watch",
        }
        for value in ("Core", "Unspecified", "Dancing")
    ]
    mapped = read(body(metric("sleep_analysis", "hr", *stages[:1])))
    assert (mapped.rows[0].sample["value"], mapped.rows[0].day) == ("Core", date(2026, 11, 3))
    assert read(body(metric("sleep_analysis", "hr", stages[1]))).rows[0].sample["value"] == "Asleep"
    assert (
        "Dancing"
        in reasons(read(body(metric("sleep_analysis", "hr", stages[2]))))["sleep_analysis"]
    )


WORKOUT_V2 = {
    "id": "A1",
    "name": "Outdoor Run",
    "start": "2026-11-03 18:00:00 +0300",
    "end": "2026-11-03 18:40:00 +0300",
    "duration": 2350.5,
    "activeEnergyBurned": {"qty": 1673.6, "units": "kJ"},
    "distance": {"qty": 5, "units": "mi"},
    "elevationUp": {"qty": 100, "units": "ft"},
    "avgHeartRate": {"qty": 150, "units": "count/min"},
    "maxHeartRate": {"qty": 171, "units": "count/min"},
    "route": [{"latitude": 1.5, "longitude": 2.5}],
    "stepCount": [{"date": "2026-11-03 18:00:00 +0300", "qty": 90}],
}


def test_a_version_2_workout():
    mapped = read({"data": {"workouts": [WORKOUT_V2]}})
    sample = mapped.rows[0].sample
    assert sample["name"] == "Outdoor Run"
    assert sample["duration"] == 2350.5
    assert sample["activeEnergy"] == pytest.approx(400)
    assert sample["distance"] == pytest.approx(8046.72)
    assert sample["elevationGain"] == pytest.approx(30.48)
    assert (sample["avgHeartRate"], sample["maxHeartRate"]) == (150, 171)
    assert set(reasons(mapped)) == {"workouts: route", "workouts: stepCount"}


def test_a_version_1_workout_is_the_same_workout():
    old = {
        "name": "Outdoor Run",
        "start": WORKOUT_V2["start"],
        "end": WORKOUT_V2["end"],
        "activeEnergy": {"qty": 400, "units": "kcal"},
        "distance": {"qty": 8, "units": "km"},
        "heartRateData": [
            {"date": WORKOUT_V2["start"], "qty": 140, "units": "bpm"},
            {"date": WORKOUT_V2["end"], "qty": 160, "units": "bpm"},
        ],
    }
    row = read({"data": {"workouts": [old]}}).rows[0]
    assert row.uid == read({"data": {"workouts": [WORKOUT_V2]}}).rows[0].uid
    assert row.sample["duration"] == 2400
    assert (row.sample["avgHeartRate"], row.sample["maxHeartRate"]) == (150, 160)


def test_where_a_person_went_is_cut_before_anything_is_kept():
    kept = without_routes({"data": {"workouts": [WORKOUT_V2], "metrics": []}, "x": 1})
    assert "latitude" not in str(kept)
    assert kept["data"]["workouts"][0]["distance"] == WORKOUT_V2["distance"]
    assert "route" in WORKOUT_V2


def test_stand_hours_come_as_a_day():
    payload = body(metric("apple_stand_hour", "count", at("03 00:00:00", 11)))
    assert read(payload).stand_hours == {date(2026, 11, 3): 11}
    assert "apple_stand_hour" in reasons(read(payload, "hours"))


def test_the_other_lists_are_named():
    mapped = read(body(stateOfMind=[{}, {}], ecg=[{}]))
    assert {item["name"]: item["count"] for item in mapped.left_out} == {
        "stateOfMind": 2,
        "ecg": 1,
    }


# ── a body of another shape ────────────────────────────────────────


@pytest.mark.parametrize(
    ("payload", "names"),
    [
        ([], '"data"'),
        ({"metric": "step_count"}, '"data"'),
        ({"data": []}, '"data"'),
        ({"data": {}}, '"metrics"'),
        ({"data": {"metrics": {}}}, '"data.metrics"'),
        ({"data": {"metrics": [3]}}, '"data.metrics[0]"'),
        ({"data": {"metrics": [{"units": "count", "data": []}]}}, '"data.metrics[0].name"'),
        ({"data": {"metrics": [{"name": "x", "units": "c"}]}}, '"data.metrics[0].data"'),
        ({"data": {"metrics": [{"name": "x", "units": 4, "data": []}]}}, "[0].units"),
        ({"data": {"workouts": "none"}}, '"data.workouts"'),
    ],
)
def test_a_wrong_shape_is_refused_with_the_name_of_the_field(payload, names):
    with pytest.raises(BodyError, match=".") as refused:
        read(payload)
    assert names in str(refused.value)


def test_the_size_counts_every_row_but_not_the_route():
    payload = body(metric("step_count", "count", at("03 00:00:00", 1), at("04 00:00:00", 1)))
    payload["data"]["workouts"] = [WORKOUT_V2]
    assert count_rows(payload) == 4


def test_an_hour_read_in_another_zone_is_the_same_hour():
    here = only(body(metric("step_count", "count", at("03 23:00:00", 5))), "hours")
    there = {"date": "2026-11-03 12:00:00 -0800", "qty": 5}
    assert only(body(metric("step_count", "count", there)), "hours").uid == here.uid
