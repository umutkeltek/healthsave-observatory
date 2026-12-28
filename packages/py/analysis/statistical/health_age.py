from collections import defaultdict
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime, time, timedelta
from math import isfinite, log
from statistics import mean


@dataclass(frozen=True)
class HealthHabits:
    resting_heart_rate: float | None
    steps: float | None
    sleep_hours: float | None
    cardio_minutes: float | None


@dataclass(frozen=True)
class HealthAgeScore:
    parts: dict[str, float]
    missing: tuple[str, ...]
    difference: float | None
    health_age: float | None
    age: int | None

    @property
    def shown_difference(self) -> float | None:
        if self.health_age is not None and self.age is not None:
            return self.health_age - self.age
        return self.difference


def _resting_heart_rate(value: float) -> float:
    if value <= 60:
        return 0
    if value <= 70:
        return (value - 60) / 10 * log(1.08)
    return log(1.08) + (value - 70) / 20 * (log(1.33) - log(1.08))


def _steps(value: float) -> float:
    return (min(value, 9_000) - 8_000) / 1_000 * log(0.88)


def _sleep(value: float) -> float:
    if value < 6:
        return (6 - value) * log(1.20)
    if value <= 9:
        return 0
    return (value - 9) * log(1.34)


def _cardio(value: float) -> float:
    if value < 115:
        return 0
    if value < 245:
        return (value - 115) / 130 * log(0.76)
    if value < 418:
        return log(0.76) + (value - 245) / 173 * (log(0.71) - log(0.76))
    if value < 500:
        return log(0.71) + (value - 418) / 82 * (log(0.68) - log(0.71))
    return log(0.68)


def score_health_age(habits: HealthHabits, age: int | None) -> HealthAgeScore:
    inputs = (
        ("resting_heart_rate", habits.resting_heart_rate, 0.7066, _resting_heart_rate),
        ("steps", habits.steps, 0.4773, _steps),
        ("sleep_hours", habits.sleep_hours, 0.8790, _sleep),
        ("cardio_minutes", habits.cardio_minutes, 0.6950, _cardio),
    )
    parts = {}
    missing = []
    for name, value, weight, curve in inputs:
        if value is None or not isfinite(value) or value < 0:
            missing.append(name)
        else:
            parts[name] = weight * curve(value) / 0.1
    difference = sum(parts.values()) if not missing else None
    health_age = None if difference is None or age is None else max(18.0, age + difference)
    return HealthAgeScore(parts, tuple(missing), difference, health_age, age)


def project_health_age(
    habits: HealthHabits,
    age: int | None,
    *,
    steps: float | None = None,
    sleep_hours: float | None = None,
    cardio_minutes: float | None = None,
) -> HealthAgeScore:
    return score_health_age(
        replace(
            habits,
            steps=habits.steps if steps is None else steps,
            sleep_hours=habits.sleep_hours if sleep_hours is None else sleep_hours,
            cardio_minutes=habits.cardio_minutes if cardio_minutes is None else cardio_minutes,
        ),
        age,
    )


@dataclass(frozen=True)
class DailyWriter:
    source_id: str
    values: Mapping[date, float]
    latest_sample_at: datetime | None = None
    named_days: frozenset[date] = frozenset()
    split_values: Mapping[date, tuple[float, float]] = field(default_factory=dict)


@dataclass(frozen=True)
class WorkoutMinute:
    start: datetime
    day: date
    bpm: float


@dataclass(frozen=True)
class HealthAgeReading:
    habits: HealthHabits
    score: HealthAgeScore
    days: dict[str, int]
    resting_source: str | None
    sleep_source: str | None
    hard_minutes_counted: int | None


@dataclass(frozen=True, slots=True)
class HealthAgeSample:
    metric: str
    start: datetime
    end: datetime
    number: float | None = None
    code: str | None = None
    writer: str | None = None
    legacy_writer_matches: int = 0
    name_key: str | None = None


@dataclass(frozen=True, slots=True)
class SyncedHealthAge:
    reading: HealthAgeReading
    used_source_names: bool
    writer_backfill_needed: bool
    writer_match_ambiguous: bool
    daily_totals_need_backfill: tuple[str, ...]


_ASLEEP_CODES = frozenset({"asleep", "core", "deep", "rem"})


def _sleep_hours(intervals: Sequence[tuple[datetime, datetime]]) -> float:
    ordered = sorted(intervals)
    covered = ordered[0][0]
    asleep = timedelta()
    for start, end in ordered:
        if end > covered:
            asleep += end - max(start, covered)
            covered = end
    return int(asleep.total_seconds()) / 3600


def _rank(writer: DailyWriter, today: date, sleep: bool) -> tuple[int, int, timedelta]:
    if sleep:
        first = today - timedelta(days=30)
        nights = [day for day in writer.values if first <= day < today]
        return -len(nights), -max(nights, default=date.min).toordinal(), timedelta()
    recent = today - timedelta(days=29)
    days = [day for day, value in writer.values.items() if day <= today and isfinite(value)]
    newest = writer.latest_sample_at or datetime.min.replace(tzinfo=UTC)
    return (
        -sum(day >= recent for day in days),
        -max(days, default=date.min).toordinal(),
        datetime.max.replace(tzinfo=UTC) - newest,
    )


def _primary_writer(
    writers: Sequence[DailyWriter], today: date, *, sleep: bool = False
) -> DailyWriter | None:
    return min(writers, key=lambda w: (_rank(w, today, sleep), w.source_id), default=None)


def _sleep_tracks(intervals: Sequence[tuple[datetime, datetime]]) -> tuple[float, float] | None:
    """Bound each watch's sleep when a block and its stages could be two watches."""
    # With an enclosing block, even slightly overlapping stages on the other
    # track belong together. A later, isolated stretch need not belong to both.
    ordered = sorted(set(intervals), key=lambda span: (span[0], span[0] - span[1]))
    groups: list[list[tuple[datetime, datetime]]] = []
    latest = datetime.min.replace(tzinfo=UTC)
    for start, end in ordered:
        if not groups or start >= latest:
            groups.append([])
        groups[-1].append((start, end))
        latest = max(latest, end)
    if all(len(group) == 1 for group in groups):
        return None
    shortest = longest = 0.0
    for group in groups:
        if len(group) == 1:
            longest += _sleep_hours(group)
            continue
        tracks = [[group[0]], [group[1]]]
        for interval in group[2:]:
            earlier = min(tracks, key=lambda track: track[-1][1])
            earlier.append(interval)
        low, high = sorted(_sleep_hours(track) for track in tracks)
        shortest += low
        longest += high
    return shortest, longest


def _resolve_writers(
    samples: Sequence[HealthAgeSample], now: datetime
) -> tuple[list[HealthAgeSample], set[str], dict[tuple[str, str], set[date]], bool]:
    # The stream key is the owner's normalized HealthKit source name. Keep each
    # metric separate: a watch can write sleep while a ring writes resting rate.
    groups: dict[tuple[str, str], list[HealthAgeSample]] = defaultdict(list)
    resolved = []
    unavailable = set()
    inferred: dict[tuple[str, str], set[date]] = defaultdict(set)
    ambiguous = False
    first = now.date() - timedelta(days=90)
    for sample in samples:
        if sample.metric not in ("sleep.stage", "vital.resting_heart_rate"):
            resolved.append(sample)
            continue
        start = sample.start.astimezone(now.tzinfo)
        day = start.date()
        if sample.metric == "sleep.stage":
            if sample.code not in _ASLEEP_CODES or not sample.start < sample.end <= now:
                continue
            day += timedelta(days=int(start.hour >= 12))
        elif sample.number is None or not isfinite(sample.number) or sample.number < 0:
            continue
        if not first <= day <= now.date():
            continue
        if sample.writer is None:
            if sample.legacy_writer_matches == 1:
                continue
            if sample.legacy_writer_matches > 1 or not sample.name_key:
                ambiguous |= sample.legacy_writer_matches > 1
                unavailable.add(sample.metric)
                continue
        if sample.name_key:
            groups[sample.metric, sample.name_key].append(sample)
        else:
            resolved.append(sample)
    for (metric, name), rows in groups.items():
        if all(row.writer for row in rows):
            resolved.extend(rows)
            continue
        ids = {row.writer for row in rows if row.writer}
        if len(ids) > 1:
            ambiguous = True
            unavailable.add(metric)
            continue
        writer = next(iter(ids), f"name:{name}")
        for row in rows:
            if row.writer is None:
                start = row.start.astimezone(now.tzinfo)
                night = metric == "sleep.stage" and start.hour >= 12
                inferred[metric, writer].add(start.date() + timedelta(days=int(night)))
            resolved.append(replace(row, writer=writer))
    return resolved, unavailable, inferred, ambiguous


def _overlap_winners(
    writer: DailyWriter, peers: Sequence[DailyWriter], today: date, *, sleep: bool
) -> Iterator[DailyWriter]:
    shared = {day: pair for day, pair in writer.split_values.items() if day in writer.named_days}
    if not shared:
        return
    first, last = min(shared), max(shared)
    single = writer.values.keys() - shared.keys()
    # A handover can start before the first shared day or finish after
    # the last. Try each chronological cut in both directions. Also check
    # an intermittent second watch and gaps between its shared dates.
    histories: set[frozenset[date]] = {frozenset()}
    if first < last:
        dates = sorted(single)
        histories.update(frozenset(dates[:i]) for i in range(1, len(dates)))
        histories.add(frozenset(day for day in single if first <= day <= last))
        # When both watches skip dates, the non-overlapping values can
        # still fall into the two distinct ranges seen on shared dates.
        low = max(pair[0] for pair in shared.values())
        high = min(pair[1] for pair in shared.values())
        if low < high:
            histories.add(frozenset(day for day in single if writer.values[day] <= low))
            histories.add(frozenset(day for day in single if writer.values[day] >= high))
    known = single - writer.named_days
    for extra in histories:
        if known & extra and known - extra:
            continue
        for index in (0, 1):
            candidates = list(peers)
            for side, days in ((index, extra), (1 - index, single - extra)):
                values = {day: pair[side] for day, pair in shared.items()}
                values.update((day, writer.values[day]) for day in days)
                candidates.append(replace(writer, values=values))
            # Without IDs we cannot break a tie by bundle ID or assign the
            # latest sample on a shared day. Test every possible winner.
            winning = min(_rank(candidate, today, sleep) for candidate in candidates)
            for candidate in candidates:
                if _rank(candidate, today, sleep) == winning:
                    yield candidate


def _possible_writers(
    writers: Sequence[DailyWriter], today: date, *, sleep: bool
) -> Iterator[DailyWriter]:
    """Check ties and sustained changes without picking a person's most extreme days."""
    best = _primary_writer(writers, today, sleep=sleep)
    if best is None:
        return
    others = [writer for writer in writers if writer is not best]
    for other in others:
        if (best.named_days or other.named_days) and _rank(best, today, sleep) == _rank(
            other, today, sleep
        ):
            yield other

    for writer in writers:
        if writer.named_days and _rank(writer, today, sleep) == _rank(best, today, sleep):
            peers = [other for other in writers if other is not writer]
            yield from _overlap_winners(writer, peers, today, sleep=sleep)

    if not best.named_days:
        return
    dates = sorted(_complete_days(best.values, today))
    # Two patterned histories can share a name without ever overlapping.
    # Only consider a split with distinct ranges, never split known IDs,
    # and keep the current resting sample for ranking, not averaging.
    if len(dates) < 14:
        return
    splits = [(dates[::2], dates[1::2])]
    splits.extend((dates[:i], dates[i:]) for i in range(2, len(dates) - 1))
    known = set(dates) - best.named_days
    for left, right in splits:
        if known.intersection(left) and known.intersection(right):
            continue
        a = {d: best.values[d] for d in left}
        b = {d: best.values[d] for d in right}
        if max(a.values()) >= min(b.values()) and max(b.values()) >= min(a.values()):
            continue
        if min(len(left), len(right)) < 7 and (
            len(set(a.values())) > 1 or len(set(b.values())) > 1
        ):
            continue
        candidates = [a, b]
        if not sleep and today in best.values:
            for current in (0, 1):
                if today not in best.named_days and known.intersection(candidates[1 - current]):
                    continue
                pair = [DailyWriter(str(i), values) for i, values in enumerate(candidates)]
                pair[current] = DailyWriter(
                    str(current),
                    {**candidates[current], today: best.values[today]},
                    best.latest_sample_at,
                )
                alternative = _primary_writer([*others, *pair], today)
                if alternative is not None:
                    yield alternative
        else:
            latest = int(right[-1] > left[-1])
            pair = [
                DailyWriter(str(i), values, best.latest_sample_at if i == latest else None)
                for i, values in enumerate(candidates)
            ]
            alternative = _primary_writer([*others, *pair], today, sleep=sleep)
            if alternative is not None:
                yield alternative


def _score_range(baseline: float, alternatives: Iterator[HealthAgeReading]) -> tuple[float, float]:
    low = high = 0.0
    for alternative in alternatives:
        difference = alternative.score.difference
        if difference is None:
            return float("-inf"), float("inf")
        change = difference - baseline
        low, high = min(low, change), max(high, change)
    return low, high


def read_synced_health_age(
    samples: Sequence[HealthAgeSample], *, now: datetime, age: int, cardio_omitted: bool = False
) -> SyncedHealthAge:
    daily_resting: dict[str, dict[date, list[float]]] = defaultdict(lambda: defaultdict(list))
    daily_sleep: dict[str, dict[date, list[tuple[datetime, datetime]]]] = defaultdict(
        lambda: defaultdict(list)
    )
    latest_resting: dict[str, datetime] = {}
    steps: dict[date, float] = {}
    exercise: dict[date, float] = {}
    minutes: list[WorkoutMinute] = []
    samples, missing_writers, inferred, writer_match_ambiguous = _resolve_writers(samples, now)
    misaligned_days: dict[str, set[date]] = defaultdict(set)
    first_day = now.date() - timedelta(days=90)
    recent_resting = now.date() - timedelta(days=14)

    for sample in samples:
        local_start = sample.start.astimezone(now.tzinfo)
        day = local_start.date()
        if sample.metric == "sleep.stage":
            night = day + timedelta(days=int(local_start.hour >= 12))
            assert sample.writer is not None
            daily_sleep[sample.writer][night].append(
                (sample.start.astimezone(UTC), sample.end.astimezone(UTC))
            )
            continue
        if sample.number is None or not isfinite(sample.number) or sample.number < 0:
            continue
        if sample.metric == "vital.resting_heart_rate":
            assert sample.writer is not None
            daily_resting[sample.writer][day].append(sample.number)
            if day >= recent_resting and sample.number > 0 and sample.end <= now:
                latest_resting[sample.writer] = max(
                    sample.end, latest_resting.get(sample.writer, sample.end)
                )
        elif sample.metric in ("activity.steps", "activity.exercise_minutes"):
            midnight = datetime.combine(day, time.min, now.tzinfo)
            next_midnight = midnight + timedelta(days=1)
            if sample.start.astimezone(UTC) == midnight.astimezone(UTC) and sample.end.astimezone(
                UTC
            ) == next_midnight.astimezone(UTC):
                totals = steps if sample.metric == "activity.steps" else exercise
                totals[day] = sample.number
            else:
                before_end = max(sample.start, sample.end - timedelta(microseconds=1))
                last_day = before_end.astimezone(now.tzinfo).date()
                misaligned_days[sample.metric].update((day, last_day))
        elif sample.metric == "vital.heart_rate" and sample.number > 0:
            minutes.append(WorkoutMinute(sample.start, day, sample.number))

    resting_writers = [
        DailyWriter(
            writer,
            {day: mean(values) for day, values in days.items()},
            latest_resting.get(writer),
            frozenset(inferred.get(("vital.resting_heart_rate", writer), ())),
            {day: (min(values), max(values)) for day, values in days.items() if len(values) > 1},
        )
        for writer, days in daily_resting.items()
        if "vital.resting_heart_rate" not in missing_writers
    ]
    sleep_writers = []
    if "sleep.stage" not in missing_writers:
        for writer, days in daily_sleep.items():
            nights = {
                day: hours
                for day, intervals in days.items()
                if any(end.astimezone(now.tzinfo).date() >= day for _, end in intervals)
                and (hours := _sleep_hours(intervals)) > 0
            }
            if nights:
                sleep_writers.append(
                    DailyWriter(
                        writer,
                        nights,
                        named_days=frozenset(inferred.get(("sleep.stage", writer), ())),
                        split_values={
                            day: tracks
                            for day in nights
                            if day in inferred.get(("sleep.stage", writer), ())
                            and len(days[day]) > 1
                            and (tracks := _sleep_tracks(days[day])) is not None
                        },
                    )
                )
    missing_totals = tuple(
        key
        for metric, key, aligned in (
            ("activity.steps", "steps", steps),
            ("activity.exercise_minutes", "cardio_minutes", exercise),
        )
        if any(
            first_day <= day < now.date() and day not in aligned for day in misaligned_days[metric]
        )
    )

    def calculate(resting: Sequence[DailyWriter], sleep: Sequence[DailyWriter]) -> HealthAgeReading:
        return read_health_age(
            today=now.date(),
            age=age,
            resting_writers=resting,
            sleep_writers=sleep,
            steps={} if "steps" in missing_totals else steps,
            exercise={} if "cardio_minutes" in missing_totals else exercise,
            workout_minutes=minutes,
            cardio_unavailable=cardio_omitted
            or "cardio_minutes" in missing_totals
            or "vital.resting_heart_rate" in missing_writers,
        )

    reading = calculate(resting_writers, sleep_writers)
    baseline = reading.score.difference
    if inferred and baseline is not None:
        # Changing the resting writer also changes rest days and the pulse
        # threshold. Sleep is additive, so combine both ranges before the age floor.
        rest = _score_range(
            baseline,
            (
                calculate([alt], sleep_writers)
                for alt in _possible_writers(resting_writers, now.date(), sleep=False)
            ),
        )
        nights = _score_range(
            baseline,
            (
                calculate(resting_writers, [alt])
                for alt in _possible_writers(sleep_writers, now.date(), sleep=True)
            ),
        )
        raw = age + baseline

        def span(low: float, high: float) -> float:
            return max(18, raw + high) - max(18, raw + low)

        if span(rest[0] + nights[0], rest[1] + nights[1]) > 0.5:
            writer_match_ambiguous = True
            resting_risk = span(*rest)
            sleep_risk = span(*nights)
            if resting_risk > 0.5 or resting_risk >= sleep_risk:
                missing_writers.add("vital.resting_heart_rate")
                resting_writers.clear()
            if sleep_risk > 0.5 or sleep_risk > resting_risk:
                missing_writers.add("sleep.stage")
                sleep_writers.clear()
            reading = calculate(resting_writers, sleep_writers)
    return SyncedHealthAge(
        reading, bool(inferred), bool(missing_writers), writer_match_ambiguous, missing_totals
    )


def _complete_days(values: Mapping[date, float], today: date) -> dict[date, float]:
    start = today - timedelta(days=90)
    return {
        day: value
        for day, value in values.items()
        if start <= day < today and isfinite(value) and value > 0
    }


def _mean(values: Mapping[date, float]) -> float | None:
    return sum(values.values()) / len(values) if len(values) >= 14 else None


def read_health_age(
    *,
    today: date,
    age: int | None,
    resting_writers: Sequence[DailyWriter],
    sleep_writers: Sequence[DailyWriter],
    steps: Mapping[date, float],
    exercise: Mapping[date, float],
    workout_minutes: Sequence[WorkoutMinute],
    cardio_unavailable: bool = False,
) -> HealthAgeReading:
    if age is not None and not 18 <= age <= 110:
        age = None
    resting_writer = _primary_writer(resting_writers, today)
    sleep_writer = _primary_writer(sleep_writers, today, sleep=True)
    resting = _complete_days(resting_writer.values, today) if resting_writer else {}
    sleep = _complete_days(sleep_writer.values, today) if sleep_writer else {}
    daily_steps = _complete_days(steps, today)
    daily_exercise = _complete_days(exercise, today)
    resting_mean = _mean(resting)
    cardio = (
        {}
        if cardio_unavailable
        else {day: daily_exercise.get(day, 0.0) for day in resting.keys() | daily_exercise.keys()}
    )
    counted = None
    if age is not None and resting_mean is not None:
        threshold = resting_mean + 0.60 * (220 - age - resting_mean)
        hard: dict[date, set[datetime]] = {}
        for minute in workout_minutes:
            if minute.day in cardio and isfinite(minute.bpm) and minute.bpm >= threshold:
                hard.setdefault(minute.day, set()).add(minute.start)
        counted = 0
        for day, minutes in hard.items():
            extra = min(len(minutes), cardio[day])
            cardio[day] += extra
            counted += int(extra)

    mean_cardio = _mean(cardio)
    habits = HealthHabits(
        resting_mean,
        _mean(daily_steps),
        _mean(sleep),
        None if mean_cardio is None else mean_cardio * 7,
    )
    return HealthAgeReading(
        habits,
        score_health_age(habits, age),
        {
            "resting_heart_rate": len(resting),
            "steps": len(daily_steps),
            "sleep_hours": len(sleep),
            "cardio_minutes": len(cardio),
        },
        resting_writer.source_id if resting_writer and resting else None,
        sleep_writer.source_id if sleep_writer and sleep else None,
        counted,
    )
