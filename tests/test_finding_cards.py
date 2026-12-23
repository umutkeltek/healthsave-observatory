"""Unit tests for the pure Finding Card builders (packet P-03).

These exercise ``analysis.statistical.finding_cards.build_card`` directly — no
DB, no engine — proving each producer type fills a
:class:`contracts.findings.FindingCard` deterministically from the math the
detectors already persist in ``structured_data``.
"""

from __future__ import annotations

from analysis.statistical.finding_cards import build_card
from contracts.findings import FINDING_CARD_SCHEMA_VERSION, FindingCard


def test_anomaly_card_carries_zscore_without_confusing_severity_with_confidence():
    sd = {
        "magnitude": 3.2,
        "direction": "up",
        "context": {"value": 72.0, "baseline_mean": 55.0, "baseline_stddev": 5.0},
    }
    card = build_card("anomaly", "vital.resting_heart_rate", sd, "alert")
    assert isinstance(card, FindingCard)
    assert card.schema_version == FINDING_CARD_SCHEMA_VERSION
    assert card.metric == "vital.resting_heart_rate"
    assert card.claim == "Resting heart rate was 72 bpm. Your usual range is 50 to 60 bpm."
    assert card.effect_size.kind == "z_score"
    assert card.effect_size.value == 3.2
    assert card.effect_size.label == "large"
    assert card.delta.absolute == 72.0 - 55.0
    assert card.delta.direction == "up"
    assert card.confidence is None  # alert severity is not certainty
    assert card.coverage.is_sufficient is True
    assert card.next_question is not None


def test_anomaly_card_post_workout_suppression_becomes_confounder():
    sd = {
        "magnitude": -2.7,
        "direction": "down",
        "context": {"value": 40.0, "baseline_mean": 55.0, "downgrade_reason": "post_workout"},
    }
    card = build_card("anomaly", "vital.hrv_sdnn", sd, "info")
    assert [c.kind for c in card.confounders] == ["post_workout"]
    assert card.confounders[0].metric == "vital.hrv_sdnn"
    assert card.claim == "Heart rate variability (SDNN) was below your usual range."


def test_anomaly_card_reads_plainly_for_the_short_names_the_check_stores():
    sd = {
        "magnitude": -2.9,
        "direction": "down",
        "context": {"value": 21.4, "baseline_mean": 46.6, "baseline_stddev": 8.7},
    }
    card = build_card("anomaly", "hrv", sd, "watch")
    assert card.claim == (
        "Heart rate variability (SDNN) was 21 ms. Your usual range is 38 to 55 ms."
    )
    assert card.next_question.prose == (
        "Does heart rate variability (SDNN) return to your usual range over the next few days?"
    )


def test_anomaly_card_keeps_one_decimal_when_the_range_is_narrow():
    sd = {
        "magnitude": 2.4,
        "direction": "up",
        "context": {"value": 36.9, "baseline_mean": 36.2, "baseline_stddev": 0.2},
    }
    card = build_card("anomaly", "body.temperature", sd, "info")
    assert "was 36.9" in card.claim
    assert "usual range is 36.0 to 36.4" in card.claim


def test_trend_card_does_not_promote_legacy_heuristic_confidence():
    sd = {
        "slope": -0.8,
        "direction": "down",
        "period_days": 30,
        "p_value": 0.004,
        "confidence": "high",
    }
    card = build_card("trend", "vital.hrv_sdnn", sd, "info")
    assert card.effect_size.kind == "slope_per_day"
    assert card.effect_size.value == -0.8
    assert card.effect_size.p_value == 0.004
    # A row stored before the day count was kept: the span would overstate it.
    assert card.current_window.label == "last 30 days"
    assert card.current_window.n is None
    assert card.confidence is None
    assert card.limitations  # linear-fit caveat present


def test_correlation_card_testable_pair_carries_experiment_candidate():
    sd = {
        "metric_a": "activity.steps",
        "metric_b": "vital.resting_heart_rate",
        "coefficient": -0.55,
        "method": "spearman",
        "period_days": 30,
        "p_value": 0.001,
    }
    card = build_card("correlation", "activity.steps~vital.resting_heart_rate", sd, "info")
    assert card.effect_size.kind == "spearman_rho"
    assert card.effect_size.label == "moderate"
    assert "in opposite directions" in card.claim
    assert card.next_question.prose.startswith("Does your ")
    assert "ABAB" not in card.next_question.prose
    ec = card.next_question.experiment_candidate
    assert ec is not None
    # Vocabulary matches /api/v2/experiments/candidates (lever = the behavior).
    assert ec.lever == "activity.steps"
    assert ec.outcome == "vital.resting_heart_rate"
    assert ec.verdict == "testable"
    assert ec.metric_a == "activity.steps" and ec.metric_b == "vital.resting_heart_rate"
    assert ec.required_days == 28
    assert card.confidence is None  # a small p-value does not establish confidence


def test_correlation_card_without_a_testable_side_asks_nothing():
    sd = {
        "metric_a": "vital.hrv_sdnn",
        "metric_b": "vital.resting_heart_rate",
        "coefficient": -0.8,
        "method": "spearman",
        "period_days": 90,
        "p_value": 0.0001,
    }
    card = build_card("correlation", "vital.hrv_sdnn~vital.resting_heart_rate", sd, "info")
    assert card.next_question is None
    assert any(line.startswith("Both metrics are physiological") for line in card.limitations)


def test_recovery_card_exposes_evidence_completeness_and_missing_inputs():
    sd = {
        "score": 63.0,
        "method": "supplement_v2_available_weight",
        "formula_version": 2,
        "signals_available": ["hrv", "resting_heart_rate", "respiratory_rate"],
        "missing_inputs": ["temperature", "sleep_efficiency"],
        "input_count": 3,
        "input_total": 5,
        "evidence_level": "partial",
    }
    card = build_card("recovery_score", "recovery", sd, "info")
    assert card is not None
    assert card.claim == "Recovery score 63"
    assert card.coverage.observation_count == 3
    assert card.coverage.note == "3 of 4 signals available"
    assert card.confidence is None  # coverage remains in its own field
    assert card.limitations == [
        "The score uses heart rate variability, resting heart rate, respiratory rate and "
        "temperature. Sleep is not part of it.",
        "Temperature was not available for this score.",
        "The score compares you with your own earlier readings. It is not a medical measurement.",
    ]
    assert "sleep" not in card.next_question.prose.lower()


def test_recovery_card_says_which_signals_the_score_uses_as_the_code_does():
    from analysis.statistical.finding_cards import RECOVERY_SIGNAL_NAMES
    from analysis.statistical.recovery import recovery_finding_data

    full = {
        "vital.hrv_sdnn": {"delta_pct_vs_baseline": 1.0},
        "vital.resting_heart_rate": {"delta_pct_vs_baseline": 1.0},
        "vital.respiratory_rate": {"delta_pct_vs_baseline": 1.0},
        "vital.wrist_temperature_deviation": {"avg": 0.1},
    }
    sd = recovery_finding_data(full)
    assert list(RECOVERY_SIGNAL_NAMES) == sd["signals_available"]
    card = build_card("recovery_score", "recovery", sd, "info")
    assert card.coverage.note == "4 of 4 signals available"
    assert not any("not available" in line or "_" in line for line in card.limitations)


def test_recovery_card_suppresses_legacy_or_thin_scores():
    legacy = {
        "score": 82.0,
        "method": "supplement_v1",
        "signals_available": ["hrv"],
        "missing_inputs": ["resting_heart_rate", "temperature", "sleep_efficiency"],
    }
    assert build_card("recovery_score", "recovery", legacy, "info") is None


def test_summary_card_uses_delta_when_sufficient_samples():
    sd = {"avg": 58.0, "delta_pct_vs_baseline": -6.4, "count": 42}
    card = build_card("summary", "vital.resting_heart_rate", sd, "info")
    assert card.delta.pct == -6.4
    assert card.delta.direction == "down"
    # Truthful baseline prose — the aggregator baseline is 30 − window days long,
    # not a flat 30 days, and the length isn't derivable from builder inputs.
    assert "recent baseline" in card.claim
    assert "30-day" not in card.claim
    assert card.baseline_window.label == "recent baseline"
    assert card.coverage.observation_count == 42


def test_summary_card_below_sample_floor_suppresses_delta_and_flags_coverage():
    # Only 2 samples in the window — a "%-vs-baseline" claim off that is noise.
    sd = {"avg": 58.0, "delta_pct_vs_baseline": -6.4, "count": 2}
    card = build_card("summary", "vital.resting_heart_rate", sd, "info")
    assert card.delta is None  # delta claim dropped
    assert "averaged" in card.claim  # falls back to the defensible avg-only claim
    assert "%" not in card.claim
    assert card.coverage.is_sufficient is False
    assert card.coverage.observation_count == 2
    assert "not analyzable" in card.coverage.note


def test_summary_card_falls_back_to_average_without_baseline():
    card = build_card("summary", "activity.steps", {"avg": 8200.0, "count": 7}, "info")
    assert "averaged" in card.claim
    assert card.delta is None


def test_unknown_type_returns_none():
    assert build_card("bogus", "x", {"foo": 1}, "info") is None


def test_thin_finding_returns_none_not_a_fabricated_card():
    # No magnitude → nothing honest to say → None (persists as schema_version 0).
    assert build_card("anomaly", "vital.hrv_sdnn", {}, "info") is None
    assert build_card("correlation", "a~b", {"metric_a": "x"}, "info") is None


def test_all_card_fields_json_serializable():
    sd = {
        "metric_a": "nutrition.caffeine",
        "metric_b": "vital.hrv_sdnn",
        "coefficient": 0.6,
        "period_days": 21,
        "p_value": 0.02,
    }
    card = build_card("correlation", "nutrition.caffeine~vital.hrv_sdnn", sd, "info")
    dumped = card.model_dump(mode="json")
    assert dumped["schema_version"] == FINDING_CARD_SCHEMA_VERSION
    assert dumped["next_question"]["experiment_candidate"]["lever"] == "nutrition.caffeine"


def test_claims_use_catalog_names_in_sentence_case():
    trend = build_card(
        "trend", "hrv", {"slope": 0.32, "direction": "up", "period_days": 30}, "info"
    )
    assert trend.claim == "Heart rate variability (SDNN) is trending up over the last 30 days"
    assert "heart rate variability (SDNN) trend" in trend.next_question.prose

    pair = build_card(
        "correlation",
        "activity.steps~activity.active_energy",
        {
            "metric_a": "activity.steps",
            "metric_b": "activity.active_energy",
            "coefficient": 0.88,
            "period_days": 90,
        },
        "info",
    )
    assert pair.claim == "Steps and active energy moved together over the last 90 days"


def test_claims_count_the_days_that_hold_data_not_the_window():
    pair = build_card(
        "correlation",
        "activity.steps~activity.active_energy",
        {
            "metric_a": "activity.steps",
            "metric_b": "activity.active_energy",
            "coefficient": 0.88,
            "period_days": 90,
            "days_with_data": 61,
        },
        "info",
    )
    assert pair.claim == (
        "Steps and active energy moved together, on 61 days with data in the last 90"
    )
    assert pair.current_window.n == 61
    assert pair.coverage.days_with_data == 61

    trend = build_card(
        "trend",
        "hrv",
        {"slope": -0.3, "direction": "down", "period_days": 30, "days_with_data": 28},
        "info",
    )
    assert trend.claim == (
        "Heart rate variability (SDNN) is trending down, on 28 days with data in the last 30"
    )
    assert trend.current_window.n == 28
    assert trend.coverage.days_with_data == 28


def test_an_old_relationship_does_not_pass_its_window_off_as_a_day_count():
    pair = build_card(
        "correlation",
        "activity.steps~activity.active_energy",
        {
            "metric_a": "activity.steps",
            "metric_b": "activity.active_energy",
            "coefficient": 0.88,
            "period_days": 90,
        },
        "info",
    )
    assert pair.current_window.n is None


def test_summary_average_reads_like_a_number_a_person_writes():
    card = build_card("summary", "activity.steps", {"avg": 8357.0, "count": 1}, "info")
    assert card.claim == "Steps averaged 8,357 over the period"
    card = build_card("summary", "body.weight", {"avg": 73.24, "count": 1}, "info")
    assert card.claim == "Body weight averaged 73.2 over the period"


def test_unknown_metric_falls_back_to_its_id():
    card = build_card(
        "trend", "custom.my_signal", {"slope": -0.1, "direction": "down", "period_days": 14}, "info"
    )
    assert card.claim == "My signal is trending down over the last 14 days"
