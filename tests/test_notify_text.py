"""What the messages say, rule by rule."""

from __future__ import annotations

import sys
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta
from types import ModuleType
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import pytest
from notify.habit import answer_line, habit_test, last_answer, side_change, side_line
from notify.record import record_lines, source_name, week_record
from notify.reminders import feed_message, feed_stop
from notify.weekly_note import WeekFacts, new_events, weekly_note

ISTANBUL = ZoneInfo("Europe/Istanbul")
SUNDAY = date(2026, 12, 20)  # the note's day; its week is Sunday 13 to Saturday 19
WEEK = [SUNDAY - timedelta(days=7 - offset) for offset in range(7)]
TUESDAY, THURSDAY, SATURDAY = WEEK[2], WEEK[4], WEEK[6]


@dataclass(frozen=True)
class Held:
    day: date
    device_label: str | None = "Apple Watch"
    plugin_id: str = "apple-healthkit-ios"


@dataclass(frozen=True)
class Event:
    claim: str
    last_day: date | None = SATURDAY
    first_stored_at: tuple[datetime, ...] = (datetime(2026, 12, 19, 5, tzinfo=UTC),)


@dataclass(frozen=True)
class Habit:
    experiment_id: UUID
    habit: str = "late coffee"
    side_today: str | None = "without"
    side_until: date | None = date(2026, 12, 24)
    changes_today: bool = False
    finished_on: date | None = None
    answer: str | None = None
    answer_with_numbers: str | None = None


@dataclass(frozen=True)
class Labelled(Habit):
    label_today: str | None = None


def every_day(label: str = "Apple Watch", *, without: tuple[date, ...] = (), weeks: int = 5):
    days = [SUNDAY - timedelta(days=back) for back in range(1, weeks * 7 + 1)]
    return [Held(day, label) for day in days if day not in without]


def record(held, *, sent: datetime | None = None, private: bool = False, note_day: date = SUNDAY):
    return week_record(
        held, note_day=note_day, last_phone_send=sent, zone=ISTANBUL, private=private
    )


def lines(held, **choices) -> list[str]:
    return record_lines(record(held, **choices))


def test_a_whole_week() -> None:
    assert lines(every_day()) == ["All 7 days arrived."]


def test_days_missing_from_every_device_are_said_once() -> None:
    held = [
        *every_day("Apple Watch", without=(TUESDAY, THURSDAY)),
        *every_day("iPhone", without=(TUESDAY, THURSDAY)),
    ]
    assert lines(held) == ["5 of 7 days arrived. Tuesday and Thursday are missing."]


def test_devices_that_differ_get_their_own_line() -> None:
    held = [*every_day("Apple Watch", without=(TUESDAY,)), *every_day("iPhone")]
    assert lines(held) == ["Apple Watch: Tuesday is missing.", "iPhone: all 7 days arrived."]


def test_many_devices_stay_three_lines() -> None:
    held = [*every_day("iPhone")]
    for index in range(5):
        held += every_day(f"Sensor {index}", without=(WEEK[index],))
    assert lines(held) == [
        "Sensor 0: Sunday is missing.",
        "Days are missing from 4 more devices.",
        "iPhone: all 7 days arrived.",
    ]


def test_a_device_that_went_quiet() -> None:
    held = [*every_day("Apple Watch", without=tuple(WEEK)), *every_day("iPhone")]
    assert lines(held)[0] == "Apple Watch: nothing arrived this week."


def test_a_scale_used_twice_a_week_has_no_gap() -> None:
    scale = [Held(SUNDAY - timedelta(days=back), "Scale") for back in range(1, 36, 3)]
    assert lines([*every_day(), *scale]) == ["All 7 days arrived."]


def test_a_source_that_is_new_has_no_gap() -> None:
    new = [Held(day, "Ring", "oura") for day in WEEK[3:]]
    assert lines([*every_day(), *new]) == ["All 7 days arrived."]


def test_a_new_server_counts_the_days_it_has() -> None:
    assert lines([Held(day) for day in WEEK[4:]]) == ["Data arrived on 3 of the last 7 days."]


def test_an_empty_week_names_the_last_day() -> None:
    held = [Held(date(2026, 12, day)) for day in range(1, 11)]
    assert lines(held) == ["Nothing arrived this week. The last day with data is Thursday, Dec 10."]
    assert lines([]) == ["Nothing arrived this week."]


def test_the_day_of_the_last_send_is_not_called_complete() -> None:
    sent = datetime(2026, 12, 19, 10, 12, tzinfo=ISTANBUL)
    assert lines(every_day(), sent=sent) == [
        "All 7 days arrived.",
        "Saturday arrived only in part: your phone last sent at 10:12 that day.",
    ]
    assert len(lines(every_day(), sent=sent.replace(hour=23, minute=40))) == 1
    assert len(lines(every_day(), sent=sent + timedelta(days=1))) == 1


def test_names_say_nothing_about_the_person_unless_they_asked() -> None:
    plugin = "apple-healthkit-ios"
    assert source_name(plugin, "Maria's Apple Watch", private=False) == "Maria's Apple Watch"
    assert source_name(plugin, "Maria's Apple Watch", private=True) == "Apple Watch"
    assert source_name(plugin, "Glucose meter", private=True) == "Another device"
    assert source_name(plugin, "HealthKit Statistics", private=True) == "Apple Health"
    assert source_name(plugin, None, private=False) == "Apple Health"
    assert source_name("oura-ring", "", private=True) == "Oura"


def facts(*, events=(), habit=None, held=None, checked: bool = True) -> WeekFacts:
    return WeekFacts(
        note_day=SUNDAY,
        record=record(every_day() if held is None else held),
        events=events,
        range_checked=checked,
        habit=habit,
    )


def note(facts_: WeekFacts, *, include_numbers: bool = False, url: str | None = None):
    return weekly_note(facts_, include_numbers=include_numbers, dashboard_url=url)


LOW = "Heart rate variability was 21 ms on Dec 19. Your usual range is 38 to 55 ms."


def test_a_quiet_week() -> None:
    message = note(facts())
    assert message.title == "Your week, Dec 13 to 19"
    assert message.body == "All 7 days arrived.\nNothing left your usual range."


def test_numbers_and_names_stay_out_until_they_are_switched_on() -> None:
    week = facts(events=(Event(LOW), Event(LOW)), habit=Habit(uuid4()))
    assert note(week).lines == (
        "All 7 days arrived.",
        "2 things left your usual range this week.",
        "Your test is running. This part lasts until Thursday.",
    )
    assert note(week, include_numbers=True).lines == (
        "All 7 days arrived.",
        "2 things left your usual range this week.",
        f"• {LOW}",
        f"• {LOW}",
        "Your test: without late coffee until Thursday.",
    )


def test_one_thing_is_one_thing() -> None:
    assert note(facts(events=(Event(LOW),))).lines[1] == "1 thing left your usual range this week."


@pytest.mark.parametrize("count", [1, 4, 5, 6, 30])
@pytest.mark.parametrize("devices", [1, 9])
@pytest.mark.parametrize("answered", [False, True])
def test_never_more_than_twelve_lines(count: int, devices: int, answered: bool) -> None:
    held = [*every_day("iPhone")]
    for index in range(devices):
        held += every_day(f"Sensor {index}", without=(WEEK[index % 7], WEEK[(index + 2) % 7]))
    week = WeekFacts(
        note_day=SUNDAY,
        record=record(held, sent=datetime(2026, 12, 19, 10, tzinfo=ISTANBUL)),
        events=[Event(f"Event {index}.") for index in range(count)],
        range_checked=True,
        habit=Habit(uuid4()),
        answer=Habit(uuid4(), side_today=None, finished_on=SUNDAY, answer="It changed.")
        if answered
        else None,
    )
    message = note(week, include_numbers=True, url="https://health.example")
    assert len(message.lines) + 1 <= 12
    shown = [line for line in message.lines if line.startswith("• Event")]
    rest = [line for line in message.lines if line.startswith("• And ")]
    assert len(shown) >= min(count, 2 if answered else 3)
    assert any("It changed." in line for line in message.lines) == answered
    assert rest == (
        [f"• And {count - len(shown)} more, on the Findings page."] if len(shown) < count else []
    )


def test_nothing_is_claimed_that_was_not_checked() -> None:
    assert note(facts(checked=False)).lines[1] == (
        "Your usual range was not checked this week: the daily analysis did not run."
    )
    assert note(facts(held=[Held(day) for day in WEEK[2:]])).lines[1] == (
        "Your usual range is not known yet: it needs 7 days of readings."
    )
    assert note(facts(held=[])).lines == ("Nothing arrived this week.",)


def test_the_dashboard_only_when_its_address_was_typed() -> None:
    assert "dashboard" not in note(facts()).body
    assert note(facts(), url="https://health.example/").lines[-1] == (
        "Your dashboard: https://health.example/"
    )


def test_a_note_tells_only_what_no_note_told_before() -> None:
    last_note = datetime(2026, 12, 13, 15, tzinfo=UTC)
    before, after = last_note - timedelta(hours=1), last_note + timedelta(hours=1)
    told = Event("told", first_stored_at=(before,))
    goes_on = Event("goes on", first_stored_at=(before, after))
    from_a_history_send = Event("old", last_day=date(2026, 3, 1), first_stored_at=(after,))
    without_a_day = Event("no day", last_day=None, first_stored_at=(after,))

    events = [told, goes_on, from_a_history_send, without_a_day]
    assert new_events(events, since=last_note, note_day=SUNDAY) == [goes_on, without_a_day]


def test_the_line_on_the_day_a_test_changes_sides() -> None:
    test = Habit(uuid4(), changes_today=True)
    said = side_change(test, today=SUNDAY, include_numbers=True)
    assert said.body == "From today: without late coffee, until Thursday."
    private = side_change(test, today=SUNDAY, include_numbers=False)
    assert private.body == "Your test changes sides today."
    far = Habit(uuid4(), side_until=date(2027, 1, 7))
    assert side_change(far, today=SUNDAY, include_numbers=True).body.endswith(
        "until Thursday, Jan 7."
    )


def test_a_finished_test_gives_its_answer() -> None:
    done = Habit(
        uuid4(),
        side_today=None,
        side_until=None,
        finished_on=SUNDAY - timedelta(days=2),
        answer="There was a clear difference between the two sides.",
        answer_with_numbers="Without late coffee you slept 22 minutes longer.",
    )
    assert answer_line(done, include_numbers=True) == (
        "Your test is finished. Without late coffee you slept 22 minutes longer."
    )
    assert answer_line(done, include_numbers=False) == (
        "Your test is finished. There was a clear difference between the two sides."
    )
    assert note(facts(habit=done)).lines == note(facts()).lines
    assert note(replace(facts(habit=done), answer=done)).lines[-1] == (
        "Your test is finished. There was a clear difference between the two sides."
    )


def test_an_answer_and_the_test_that_runs_now_are_two_lines() -> None:
    done = Habit(uuid4(), side_today=None, finished_on=SUNDAY, answer="No clear difference.")
    week = replace(facts(habit=Habit(uuid4(), side_until=SUNDAY)), answer=done)
    assert note(week).lines[-2:] == (
        "Your test is finished. No clear difference.",
        "Your new test is running. This part lasts until tonight.",
    )
    assert note(week, include_numbers=True).lines[-1] == (
        "Your new test: without late coffee until tonight."
    )


def test_a_note_sent_a_day_late_tells_the_side_of_the_day_it_is_sent() -> None:
    monday = SUNDAY + timedelta(days=1)
    test = Habit(uuid4(), habit="late coffee", side_today="with", side_until=monday)
    late = replace(facts(habit=test), sent_on=monday)
    said = note(late, include_numbers=True).lines[-1]
    assert said == "Your test: with late coffee until tonight."


def test_the_habit_is_not_named_in_an_answer_without_numbers() -> None:
    named = Habit(
        uuid4(), side_today=None, finished_on=SUNDAY, answer="Late coffee made a difference."
    )
    assert answer_line(named, include_numbers=False) == (
        "Your test is finished. The answer is on your dashboard."
    )


def test_a_test_that_has_not_started_says_nothing() -> None:
    assert side_line(Habit(uuid4(), side_today=None), today=SUNDAY, include_numbers=True) is None
    assert side_line(None, today=SUNDAY, include_numbers=True) is None


async def test_a_server_without_habit_tests_has_none(monkeypatch) -> None:
    monkeypatch.setitem(sys.modules, "analysis.habit_tests", None)
    assert await habit_test(None, SUNDAY) is None  # type: ignore[arg-type]
    assert await last_answer(None, SUNDAY) is None  # type: ignore[arg-type]

    asked = []

    async def habit_test_status(session, today):
        asked.append((session, today))
        return "a test"

    module = ModuleType("analysis.habit_tests")
    module.habit_test_status = habit_test_status  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "analysis.habit_tests", module)
    assert await habit_test("session", SUNDAY) == "a test"  # type: ignore[arg-type]
    assert asked == [("session", SUNDAY)]


def stop(now: datetime, sent: datetime):
    return feed_stop(now, last_phone_send=sent, note_hour=18, zone=ISTANBUL)


SENT = datetime(2026, 12, 10, 9, 30, tzinfo=ISTANBUL)  # a Thursday


def at(day: int, hour: int) -> datetime:
    return datetime(2026, 12, day, hour, tzinfo=ISTANBUL)


def test_the_reminder_comes_the_day_before_a_day_is_lost() -> None:
    assert stop(at(14, 23), SENT) is None
    assert stop(at(15, 17), SENT) is None
    due = stop(at(15, 18), SENT)
    assert due is not None
    # Wednesday the 9th is the last whole day: the reminder is six days after it.
    assert (due.key, due.due_at) == ("gap:2026-12-10", at(15, 18))
    assert feed_message(due).body == (
        "Nothing has arrived since Thursday. Open HealthSave and send by tomorrow "
        "and no day is lost."
    )


def test_on_the_last_day_it_says_today_and_not_at_night() -> None:
    assert stop(at(16, 3), SENT) is None
    due = stop(at(16, 8), SENT)
    assert due is not None and due.key == "gap:2026-12-10"
    assert "send by today and no day is lost" in feed_message(due).body


def test_after_that_it_names_the_days_a_short_send_leaves_out() -> None:
    assert stop(at(17, 17), SENT) is None
    first = stop(at(17, 18), SENT)
    assert first is not None
    assert feed_message(first).lines == (
        "Nothing has arrived since Thursday, Dec 10.",
        "Sync Latest Changes carries 7 days, so today it leaves out Thursday, Dec 10.",
        "Backfill Past Data sends the full history and fills it.",
    )
    later = stop(at(20, 18), SENT)
    assert later is not None and later.key == first.key
    late = datetime(2026, 12, 10, 23, 30, tzinfo=UTC)
    zones = [ISTANBUL, ZoneInfo("America/New_York")]
    stops = [feed_stop(at(17, 23), last_phone_send=late, note_hour=8, zone=zone) for zone in zones]
    assert [found.sent_on.day for found in stops if found] == [11, 10]
    assert len({found.key for found in stops if found}) == 1
    assert feed_message(later).lines[1:] == (
        "Sync Latest Changes carries 7 days, so today it leaves out Dec 10 to Dec 13.",
        "Backfill Past Data sends the full history and fills them.",
    )


def test_another_app_is_named_and_gets_its_own_advice() -> None:
    due = feed_stop(
        at(15, 18), last_phone_send=SENT, note_hour=18, zone=ISTANBUL, app="Health Auto Export"
    )
    assert due is not None
    assert feed_message(due).lines == (
        "Nothing has arrived from Health Auto Export since Thursday.",
        "Open the app and check that its automation is on. "
        "Its Manual Upload sends the days in between.",
    )


@pytest.mark.parametrize("label", ["Health Auto Export", None])
def test_the_other_app_keeps_its_name_in_a_private_message(label) -> None:
    assert source_name("health-auto-export", label, private=True) == "Health Auto Export"


def test_a_phone_that_never_sent_or_was_put_away_gets_no_reminder() -> None:
    assert feed_stop(at(20, 18), last_phone_send=None, note_hour=18, zone=ISTANBUL) is None
    assert stop(datetime(2027, 1, 20, 18, tzinfo=ISTANBUL), SENT) is None


def test_no_message_sells_anything() -> None:
    said = " ".join(
        feed_message(due).body
        for day in range(15, 31)
        if (due := stop(at(day, 18), SENT)) is not None
    )
    assert "Pro" not in said and "buy" not in said.lower() and "upgrade" not in said.lower()


def test_a_side_is_told_in_the_persons_own_words_for_it() -> None:
    test = Labelled(
        uuid4(), habit="no coffee after 14:00", changes_today=True, label_today="Coffee as usual"
    )
    numbers = side_change(test, today=SUNDAY, include_numbers=True)
    assert numbers.lines[0].startswith("From today: “Coffee as usual”, until ")
    line = side_line(test, today=SUNDAY, include_numbers=True)
    assert line is not None and line.startswith("Your test: “Coffee as usual” until ")

    plain = side_change(test, today=SUNDAY, include_numbers=False)
    assert plain.lines == ("Your test changes sides today.",)
    assert "coffee" not in (side_line(test, today=SUNDAY, include_numbers=False) or "").lower()


@pytest.mark.parametrize(
    ("answer", "line"),
    [
        (
            "Your test is over. No clear difference between the two sides.",
            "Your test is over. No clear difference between the two sides.",
        ),
        ("It changed.", "Your test is finished. It changed."),
    ],
)
def test_an_answer_says_only_once_that_the_test_is_over(answer: str, line: str) -> None:
    done = Habit(uuid4(), side_today=None, finished_on=SUNDAY, answer=answer)
    assert answer_line(done, include_numbers=False) == line


def test_a_part_that_ends_today_says_tonight_not_the_name_of_today() -> None:
    last = Habit(uuid4(), side_until=SUNDAY)
    named = side_line(last, today=SUNDAY, include_numbers=True)
    plain = side_line(last, today=SUNDAY, include_numbers=False)
    assert named == "Your test: without late coffee until tonight."
    assert plain == "Your test is running. This part lasts until tonight."
