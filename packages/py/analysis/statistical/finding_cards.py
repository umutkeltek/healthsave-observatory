"""Deterministic Finding Card builders — the content model, computed.

Brain-1, pure: each function turns one persisted finding's ``structured_data``
(the math the detectors already did) into a :class:`contracts.findings.FindingCard`.
No DB, no HTTP, no LLM — this module imports only ``contracts`` and its pure
sibling :mod:`analysis.statistical.experiment_readiness`, so it unit-tests
without a database and never violates the two-brain seal (the narrator later
renders these cards; it never builds one).

The single entry point is :func:`build_card`, which the analysis engine calls at
its one finding-insertion seam. It dispatches on ``finding_type``; an unknown
type (or a finding too thin to describe honestly) returns ``None`` so the finding
still persists with a ``NULL`` card and is served as ``schema_version 0``.

Field provenance (all deterministic, from existing math):
* delta / effect size  → the detector's own numbers (z-score, Spearman ρ, slope,
  %-vs-baseline).
* coverage             → the ``gates.py`` sufficiency thresholds the finding cleared.
* confounders          → the detectors' context suppressions (post-workout HRV
  downgrade, etc.).
* next_question        → rule-generated per type; a correlation has one only when
  the readiness classifier finds a promotable :class:`ExperimentCandidateRef`.
"""

from __future__ import annotations

from typing import Any

from contracts.findings import (
    Confounder,
    Coverage,
    Delta,
    EffectSize,
    ExperimentCandidateRef,
    FindingCard,
    NextQuestion,
    WindowRef,
)

from contracts import ontology

from ..change_phrasing import percent_change_phrase
from . import experiment_readiness as readiness
from .gates import MINIMUM_DATA_REQUIREMENTS

# A "ran X% vs baseline" delta claim needs enough samples in the window to be
# meaningful — a single reading's %-vs-baseline is noise, not a signal. No entry
# in MINIMUM_DATA_REQUIREMENTS fits (``weekly_summary`` is day-based, not
# observation-based, so reusing it would conflate days with samples), so we name
# a conservative sample floor here. Below it, a summary card drops the delta
# claim and says why, rather than asserting a percentage it can't stand behind.
_SUMMARY_DELTA_MIN_SAMPLES = 5


def _short(metric_id: str | None) -> str:
    """Human tail of a metric id (``vital.resting_heart_rate`` → ``resting heart rate``)."""
    if not metric_id:
        return "this metric"
    return readiness._short(metric_id)


# Short names the anomaly and trend checks still store, mapped to the wire
# name the ontology knows them by, and to the catalog id that holds their unit.
_LEGACY_WIRE = {"hrv": "heart_rate_variability"}
_LEGACY_ID = {
    "heart_rate": "vital.heart_rate",
    "hrv": "vital.hrv_sdnn",
    "resting_heart_rate": "vital.resting_heart_rate",
}
_BY_WIRE: dict[str, str] = {}
for _metric in ontology.all_metrics():
    for _mapping in _metric.source_mappings:
        _BY_WIRE.setdefault(_mapping.source_metric, _metric.display_name)


def _sentence_case(display: str) -> str:
    """``Heart Rate Variability (SDNN)`` → ``Heart rate variability (SDNN)``.

    Later words are lowered unless they are acronyms or carry digits (SDNN, VO2).
    """
    words = display.split(" ")
    out = [words[0]]
    for word in words[1:]:
        core = word.strip("()")
        keep = any(ch.isdigit() for ch in core) or (len(core) > 1 and core.isupper())
        out.append(word if keep else word.lower())
    return " ".join(out)


def _name(metric_id: str | None, *, start: bool = False) -> str:
    """The metric's catalog name for a sentence: ``Resting heart rate`` at the start,
    ``resting heart rate`` mid-sentence. Falls back to the id's tail."""
    if not metric_id:
        return "This metric" if start else "this metric"
    definition = ontology.get_metric(metric_id)
    display = (
        definition.display_name
        if definition is not None
        else _BY_WIRE.get(_LEGACY_WIRE.get(metric_id, metric_id))
    )
    text = _sentence_case(display) if display else _short(metric_id)
    if start:
        return text[:1].upper() + text[1:]
    first, _, rest = text.partition(" ")
    if len(first) > 1 and first.isupper():
        return text
    return (first[:1].lower() + first[1:]) + (f" {rest}" if rest else "")


def metric_name(metric_id: str | None, *, start: bool = False) -> str:
    """Public form of :func:`_name`, for the narrator prompt's input lines."""
    return _name(metric_id, start=start)


def metric_unit(metric_id: str | None) -> str | None:
    """The catalog unit worth printing after a value (``bpm``, ``ms``, ``kg``); none for counts."""
    if not metric_id:
        return None
    definition = ontology.get_metric(_LEGACY_ID.get(metric_id, metric_id))
    unit = definition.canonical_unit if definition is not None else None
    return None if unit in (None, "", "count", "1") else unit


def reading_and_usual_range(
    metric_id: str | None, context: dict[str, Any]
) -> tuple[str, str] | None:
    """``("21 ms", "38 to 55 ms")``: a reading beside the person's usual range.

    The range is the baseline mean plus and minus one standard deviation, in
    whole numbers unless both ends would then read the same. ``None`` when the
    stored context lacks a number.
    """
    reading = _num(context.get("value"))
    mean = _num(context.get("baseline_mean"))
    spread = _num(context.get("baseline_stddev"))
    if reading is None or mean is None or spread is None:
        return None
    low, high = mean - spread, mean + spread
    digits = 1 if f"{low:.0f}" == f"{high:.0f}" else 0
    unit = metric_unit(metric_id)
    suffix = f" {unit}" if unit else ""
    return (
        f"{reading:,.{digits}f}{suffix}",
        f"{low:,.{digits}f} to {high:,.{digits}f}{suffix}",
    )


def period_phrase(sd: dict[str, Any]) -> str:
    """``, on 61 days with data in the last 90``; the period alone when an older
    row does not say how many of its days held data."""
    period, days = sd.get("period_days"), sd.get("days_with_data")
    if not period:
        return ""
    if not isinstance(days, int):
        return f" over the last {period} days"
    return f", on {days} days with data in the last {period}"


def moved_phrase(coefficient: float) -> str:
    return "moved in opposite directions" if coefficient < 0 else "moved together"


def _days_coverage(sd: dict[str, Any], **fields: Any) -> Coverage | None:
    days = sd.get("days_with_data")
    if isinstance(days, int):
        fields["days_with_data"] = days
    return Coverage(**fields) if fields else None


def _amount(value: float) -> str:
    """``8357.0`` → ``8,357``; ``73.24`` → ``73.2``."""
    return f"{value:,.0f}" if abs(value) >= 100 else f"{value:.1f}"


def _z_label(z: float) -> str:
    az = abs(z)
    if az >= 3.0:
        return "large"
    if az >= 2.5:
        return "moderate"
    return "small"


def _rho_label(rho: float) -> str:
    a = abs(rho)
    if a >= 0.7:
        return "strong"
    if a >= 0.5:
        return "moderate"
    return "weak"


def _num(value: Any) -> float | None:
    return float(value) if isinstance(value, int | float) else None


# ──────────────────────────────────────────────────────────────────
#  Per-type builders
# ──────────────────────────────────────────────────────────────────


def _anomaly_card(
    metric: str | None, sd: dict[str, Any], severity: str | None
) -> FindingCard | None:
    z = _num(sd.get("magnitude"))
    if metric is None or z is None:
        return None
    direction = sd.get("direction")
    context = sd.get("context") if isinstance(sd.get("context"), dict) else {}
    value = _num(context.get("value"))
    baseline_mean = _num(context.get("baseline_mean"))

    plain = reading_and_usual_range(metric, context)
    if plain is not None:
        claim = f"{_name(metric, start=True)} was {plain[0]}. Your usual range is {plain[1]}."
    else:
        above_below = "above" if direction == "up" else "below"
        claim = f"{_name(metric, start=True)} was {above_below} your usual range."

    delta = None
    if value is not None and baseline_mean is not None:
        delta = Delta(
            absolute=value - baseline_mean,
            direction="up" if direction == "up" else "down" if direction == "down" else "flat",
        )

    confounders: list[Confounder] = []
    if context.get("downgrade_reason") == "post_workout":
        confounders.append(
            Confounder(
                kind="post_workout",
                description=(
                    "a workout within the preceding 4 hours likely explains part of "
                    "this deviation — severity was downgraded accordingly"
                ),
                metric=metric,
            )
        )

    req = MINIMUM_DATA_REQUIREMENTS["anomaly_detection"]
    return FindingCard(
        claim=claim,
        metric=metric,
        finding_type="anomaly",
        current_window=WindowRef(label="detection window", end=_parse_dt(sd.get("detected_at"))),
        baseline_window=WindowRef(label="preceding personal baseline"),
        delta=delta,
        effect_size=EffectSize(value=z, kind="z_score", label=_z_label(z)),
        coverage=Coverage(
            is_sufficient=True,
            note=(
                f"cleared ≥{int(req['min_observations'])} observations over "
                f"≥{int(req['min_days'])} days of baseline"
            ),
        ),
        confidence=None,
        limitations=["Deviation size is not a calibrated confidence or medical-risk estimate."],
        confounders=confounders,
        next_question=NextQuestion(
            prose=f"Does {_name(metric)} return to your usual range over the next few days?"
        ),
    )


def _trend_card(metric: str | None, sd: dict[str, Any]) -> FindingCard | None:
    slope = _num(sd.get("slope"))
    if metric is None or slope is None:
        return None
    direction = sd.get("direction")
    period_days = sd.get("period_days")
    p_value = _num(sd.get("p_value"))

    claim = f"{_name(metric, start=True)} is trending {direction or 'flat'}{period_phrase(sd)}"
    req = MINIMUM_DATA_REQUIREMENTS["trend_analysis"]
    return FindingCard(
        claim=claim,
        metric=metric,
        finding_type="trend",
        current_window=WindowRef(label=f"last {period_days} days", n=sd.get("days_with_data")),
        effect_size=EffectSize(value=slope, kind="slope_per_day", p_value=p_value),
        coverage=_days_coverage(
            sd,
            is_sufficient=True,
            note=(
                f"cleared ≥{int(req['min_observations'])} observations over "
                f"≥{int(req['min_days'])} days"
            ),
        ),
        confidence=None,
        limitations=[
            "linear fit — a changepoint or plateau within the window is not modeled",
            "Exploratory p-value; repeated tests and serial dependence are not accounted for. "
            "Medical significance is not assessed.",
        ],
        next_question=NextQuestion(
            prose=(
                f"Is this {_name(metric)} trend tied to a recent change "
                "worth pinning on your timeline?"
            )
        ),
    )


def _correlation_card(metric: str | None, sd: dict[str, Any]) -> FindingCard | None:
    metric_a = sd.get("metric_a")
    metric_b = sd.get("metric_b")
    coefficient = _num(sd.get("coefficient"))
    if not metric_a or not metric_b or coefficient is None:
        return None
    period_days = sd.get("period_days")
    p_value = _num(sd.get("p_value"))

    claim = (
        f"{_name(metric_a, start=True)} and {_name(metric_b)} "
        f"{moved_phrase(coefficient)}{period_phrase(sd)}"
    )

    next_q = None
    no_experiment = []
    verdict = readiness.classify_candidate(metric_a, metric_b)
    if verdict.verdict == readiness.TESTABLE:
        next_q = NextQuestion(
            prose=(
                f"Does your {_name(verdict.outcome)} change when you change "
                f"your {_name(verdict.lever)}?"
            ),
            experiment_candidate=ExperimentCandidateRef(
                metric_a=metric_a,
                metric_b=metric_b,
                verdict=verdict.verdict,
                lever=verdict.lever,
                outcome=verdict.outcome,
                suggested_protocol=verdict.suggested_protocol,
                required_days=verdict.required_days,
            ),
        )
    else:
        no_experiment = [verdict.rationale]

    return FindingCard(
        claim=claim,
        metric=metric or f"{metric_a}~{metric_b}",
        finding_type="correlation",
        current_window=WindowRef(
            label=f"last {period_days} days",
            n=sd.get("days_with_data"),
        ),
        coverage=_days_coverage(sd),
        effect_size=EffectSize(
            value=coefficient,
            kind="spearman_rho",
            label=_rho_label(coefficient),
            p_value=p_value,
        ),
        confidence=None,
        limitations=[
            "correlation is not causation; same-day alignment only (no lag modeled yet)",
            "Exploratory p-value; repeated tests and serial dependence are not accounted for. "
            "Medical significance is not assessed.",
            *no_experiment,
        ],
        next_question=next_q,
    )


# What the score uses today, in the order the mapping reads it (``recovery.py``).
# Sleep has a published weight but never reaches the score.
RECOVERY_SIGNAL_NAMES: dict[str, str] = {
    "hrv": "heart rate variability",
    "resting_heart_rate": "resting heart rate",
    "respiratory_rate": "respiratory rate",
    "temperature": "temperature",
}


def _recovery_card(metric: str | None, sd: dict[str, Any]) -> FindingCard | None:
    score = _num(sd.get("score"))
    input_count = sd.get("input_count")
    input_total = sd.get("input_total")
    formula_version = sd.get("formula_version")
    missing = sd.get("missing_inputs") or []
    names = list(RECOVERY_SIGNAL_NAMES.values())
    signals = f"{', '.join(names[:-1])} or {names[-1]}"
    if (
        score is None
        or not isinstance(input_count, int)
        or not isinstance(input_total, int)
        or input_count < 3
        or input_total < input_count
        or formula_version != 2
    ):
        return None
    return FindingCard(
        claim=f"Recovery score {score:.0f}",
        metric=metric or "recovery",
        finding_type="recovery_score",
        coverage=Coverage(
            is_sufficient=True,
            observation_count=input_count,
            note=f"{input_count} of {len(names)} signals available",
        ),
        confidence=None,
        limitations=[
            f"The score uses {signals.replace(' or ', ' and ')}. Sleep is not part of it.",
            *(
                f"{name.capitalize()} was not available for this score."
                for key, name in RECOVERY_SIGNAL_NAMES.items()
                if key in missing
            ),
            "The score compares you with your own earlier readings. "
            "It is not a medical measurement.",
        ],
        next_question=NextQuestion(prose=f"Which signal moved the score most: {signals}?"),
    )


def _summary_card(metric: str | None, sd: dict[str, Any]) -> FindingCard | None:
    if metric is None:
        return None
    avg = _num(sd.get("avg"))
    delta_pct = _num(sd.get("delta_pct_vs_baseline"))
    count = sd.get("count") or sd.get("sample_count")
    n = int(count) if isinstance(count, int) else None

    # A delta claim is only honest with enough samples behind it (see
    # _SUMMARY_DELTA_MIN_SAMPLES). Below the floor — or when the sample count is
    # unknown — we drop the delta and say so, instead of asserting a percentage
    # off one or two readings.
    delta_is_analyzable = (
        delta_pct is not None and n is not None and n >= _SUMMARY_DELTA_MIN_SAMPLES
    )

    if delta_is_analyzable:
        direction = "up" if delta_pct > 0 else "down" if delta_pct < 0 else "flat"
        # The aggregator baseline is (end − 30d → window_start), i.e. 30 − window
        # days long — the exact length isn't derivable from the builder's inputs,
        # so we say "recent baseline" rather than overstate it as "30-day".
        phrase = percent_change_phrase(delta_pct)
        claim = f"{_name(metric, start=True)} {phrase} vs your recent baseline"
        delta = Delta(pct=delta_pct, direction=direction)
        baseline_window = WindowRef(label="recent baseline")
        coverage = Coverage(observation_count=n)
    elif avg is not None:
        claim = f"{_name(metric, start=True)} averaged {_amount(avg)} over the period"
        delta = None
        baseline_window = None
        if delta_pct is not None:
            # A delta existed but too few samples to stand behind it — flag the
            # insufficiency explicitly rather than silently dropping it.
            samples = f"only {n} sample(s)" if n is not None else "an unknown sample count"
            coverage = Coverage(
                is_sufficient=False,
                observation_count=n,
                note=(
                    f"{samples} in window — delta vs your baseline not analyzable "
                    f"(needs ≥{_SUMMARY_DELTA_MIN_SAMPLES})"
                ),
            )
        else:
            coverage = Coverage(observation_count=n)
    else:
        return None

    return FindingCard(
        claim=claim,
        metric=metric,
        finding_type="summary",
        current_window=WindowRef(label="reporting period", n=n),
        baseline_window=baseline_window,
        delta=delta,
        coverage=coverage,
    )


def _parse_dt(value: Any):
    """Best-effort ISO → datetime (structured_data stores it as a string)."""
    from datetime import datetime

    if isinstance(value, datetime):
        return value
    if isinstance(value, str):
        try:
            return datetime.fromisoformat(value)
        except ValueError:
            return None
    return None


_BUILDERS = {
    "anomaly": lambda metric, sd, severity: _anomaly_card(metric, sd, severity),
    "trend": lambda metric, sd, severity: _trend_card(metric, sd),
    "correlation": lambda metric, sd, severity: _correlation_card(metric, sd),
    "recovery_score": lambda metric, sd, severity: _recovery_card(metric, sd),
    "summary": lambda metric, sd, severity: _summary_card(metric, sd),
}


def build_card(
    finding_type: str,
    metric: str | None,
    structured_data: dict[str, Any] | None,
    severity: str | None = None,
) -> FindingCard | None:
    """Build a :class:`FindingCard` for one finding, or ``None`` if it can't be described.

    Pure + deterministic. Unknown ``finding_type`` (or a finding too thin to fill
    ``claim`` honestly) returns ``None`` — the finding then persists with a
    ``NULL`` card and is served as ``schema_version 0``.
    """
    builder = _BUILDERS.get(finding_type)
    if builder is None:
        return None
    sd = structured_data if isinstance(structured_data, dict) else {}
    return builder(metric, sd, severity)


__all__ = [
    "RECOVERY_SIGNAL_NAMES",
    "build_card",
    "metric_name",
    "metric_unit",
    "moved_phrase",
    "period_phrase",
    "reading_and_usual_range",
]
