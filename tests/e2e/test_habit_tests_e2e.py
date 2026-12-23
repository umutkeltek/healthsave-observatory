"""E2E: a habit test in the database, from the draw to the one answer.

The rule has its own tests (``test_habit_test_stats.py``). These hold what only
the database can show: one test at a time, marks, the stop, the single answer,
one device per test, the person's time zone, and that no error repeats the
person's words.
"""

from __future__ import annotations

import os
import random
from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, time, timedelta
from uuid import NAMESPACE_URL, uuid4, uuid5
from zoneinfo import ZoneInfo

import pytest
from analysis import habit_tests
from analysis.statistical import habit_test as rule
from contracts.analytical_time import AnalyticalTime
from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from storage.ports import OWN_HABIT
from storage.timescale.habit_tests import HabitTestNotSavedError, HabitTestRow
from storage.timescale.habit_tests import default_repository as tests_

DATABASE_URL = os.getenv("E2E_DATABASE_URL")

pytestmark = [
    pytest.mark.e2e,
    pytest.mark.skipif(not DATABASE_URL, reason="set E2E_DATABASE_URL to run e2e"),
]

RHR = "vital.resting_heart_rate"
SECRET = "no wine with the neighbour"
# A clock change (25 October 2026) falls inside the 32 days.
BERLIN = AnalyticalTime("Europe/Berlin")
START = date(2026, 10, 10)
ORDER = rule.DESIGN.orders[1234]
END = START + timedelta(days=rule.TEST_DAYS)


@pytest.fixture
async def session() -> AsyncIterator[AsyncSession]:
    """Everything a test writes is rolled back, also what it "commits"."""
    engine = create_async_engine(DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://", 1))
    async with engine.connect() as connection:
        outer = await connection.begin()
        await connection.execute(text("DELETE FROM habit_tests"))
        await connection.execute(text("DELETE FROM canonical_observations"))
        factory = async_sessionmaker(
            connection, expire_on_commit=False, join_transaction_mode="create_savepoint"
        )
        async with factory() as open_session:
            yield open_session
        await outer.rollback()
    await engine.dispose()


@pytest.fixture(autouse=True)
def _saved_zone(monkeypatch: pytest.MonkeyPatch) -> None:
    import storage.defaults

    async def saved(_session: AsyncSession) -> AnalyticalTime:
        return BERLIN

    monkeypatch.setattr(storage.defaults, "saved_analytical_time", saved)


async def begin(session: AsyncSession, **changes: object) -> HabitTestRow | None:
    values = {
        "habit": SECRET,
        "label_with": SECRET,
        "label_without": "as usual",
        "outcome_metric_id": RHR,
        "start_date": START,
        "drawn_order": ORDER,
        "block_days": rule.DESIGN.block_days,
        "rule_version": rule.RULE_VERSION,
        "could_find": 2.5,
    }
    return await tests_.start(session, **(values | changes))


async def put_at(
    session: AsyncSession, at: datetime, value: float, *, metric: str = RHR, source: str = "watch"
) -> None:
    device = str(uuid5(NAMESPACE_URL, source))
    await session.execute(
        text(
            """
            INSERT INTO canonical_observations (
              id, metric_id, ontology_version, value_type, numeric_value, interval_start,
              interval_end, source_id, stream_id, provenance, normalizer_id, normalizer_version,
              dedup_key
            ) VALUES (
              :id, :metric, '1', 'quantity', :value, :at, :at, :source, :source, '{}', 'made-up',
              '1', :key
            )
            """
        ),
        {
            "id": str(uuid4()),
            "key": str(uuid4()),
            "metric": metric,
            "at": at,
            "value": value,
            "source": device,
        },
    )


async def put(
    session: AsyncSession, values: dict[date, float], *, metric: str = RHR, source: str = "watch"
) -> None:
    for day, value in values.items():
        at = datetime.combine(day, time(6, 0), ZoneInfo(BERLIN.time_zone))
        await put_at(session, at, value, metric=metric, source=source)


def noon(day: date) -> datetime:
    return datetime.combine(day, time(12, 0), ZoneInfo(BERLIN.time_zone)).astimezone(UTC)


def living_by(row: HabitTestRow, *, effect: float, seed: int = 1) -> dict[date, float]:
    """A quiet month where the habit moves the day after it by ``effect``."""
    noise = random.Random(seed)
    values = {}
    for n in range(rule.TEST_DAYS + 1):
        day = row.start_date + timedelta(days=n)
        before = rule.stretch_on(row.drawn_order, row.start_date, day - timedelta(days=1))
        moved = effect if before and before.side == rule.WITH else 0.0
        values[day] = 60 + noise.gauss(0, 1) + moved
    return values


async def test_a_second_test_is_refused_and_leaves_nothing_behind(session: AsyncSession) -> None:
    first = await begin(session)
    assert first is not None
    assert first.running

    async def experiments() -> int:
        return await session.scalar(text("SELECT count(*) FROM experiments"))

    count = await experiments()
    assert await begin(session, habit="another one") is None
    assert await experiments() == count
    assert [row.experiment_id for row in await tests_.list(session)] == [first.experiment_id]

    assert await tests_.stop(session, experiment_id=first.experiment_id)
    assert await begin(session, habit="another one") is not None


async def test_the_shared_table_holds_none_of_the_persons_words(session: AsyncSession) -> None:
    row = await begin(session)
    shared = (
        await session.execute(
            text("SELECT * FROM experiments WHERE id = :id"), {"id": str(row.experiment_id)}
        )
    ).one()
    assert shared.lever_metric_id == OWN_HABIT
    assert shared.design == row.drawn_order
    assert shared.block_days == 2
    assert shared.status == "collecting"
    assert SECRET not in str(tuple(shared))


async def test_an_error_does_not_repeat_the_persons_words(session: AsyncSession) -> None:
    with pytest.raises(HabitTestNotSavedError) as caught:
        await begin(session, label_without="")  # the table refuses an empty label
    assert SECRET not in str(caught.value)
    assert caught.value.__suppress_context__


async def test_a_day_can_be_marked_and_taken_back(session: AsyncSession) -> None:
    row = await begin(session)
    day = START + timedelta(days=3)
    for _ in range(2):
        await habit_tests.mark_day(session, row, day=day, missed=True, today=day)
    assert (await tests_.get(session, experiment_id=row.experiment_id)).missed_days == (day,)
    await habit_tests.mark_day(session, row, day=day, missed=False, today=day)
    assert (await tests_.get(session, experiment_id=row.experiment_id)).missed_days == ()

    for outside in (START - timedelta(days=1), day + timedelta(days=1), END):
        with pytest.raises(habit_tests.HabitTestError):
            await habit_tests.mark_day(session, row, day=outside, missed=True, today=day)


async def test_a_stopped_test_gives_no_answer(session: AsyncSession) -> None:
    row = await begin(session)
    await put(session, living_by(row, effect=-6))
    await habit_tests.stop(session, row)
    assert not await habit_tests.finish_if_due(session, noon(END + timedelta(days=5)))
    stopped = await tests_.get(session, experiment_id=row.experiment_id)
    assert stopped.stopped
    assert stopped.answer is None
    assert stopped.status == "abandoned"
    assert await habit_tests.habit_test_status(session, END) is None
    with pytest.raises(habit_tests.HabitTestError):
        await habit_tests.mark_day(session, row, day=START, missed=True, today=START)


async def test_a_test_stopped_by_an_older_version_is_stopped_here_too(
    session: AsyncSession,
) -> None:
    from storage.defaults import experiment_repository

    row = await begin(session)
    await put(session, living_by(row, effect=-6))
    await experiment_repository().set_status(
        session, experiment_id=row.experiment_id, status="abandoned"
    )
    assert (await tests_.get(session, experiment_id=row.experiment_id)).stopped
    assert not await habit_tests.finish_if_due(session, noon(END))
    assert not await tests_.finish(
        session, experiment_id=row.experiment_id, finished_on=END, answer="changed", result={}
    )
    assert await begin(session) is not None


async def test_an_analysis_by_an_older_version_does_not_take_the_answer_away(
    session: AsyncSession,
) -> None:
    from storage.defaults import experiment_repository

    row = await begin(session)
    await put(session, living_by(row, effect=-5))
    # What "Analyze" of 1.7 leaves behind after the last day.
    experiments = experiment_repository()
    await experiments.insert_result(
        session,
        experiment_id=row.experiment_id,
        kind="controlled",
        direction="flat",
        diff=0.0,
        effect_size=0.0,
        p_value=0.8,
        inference="randomization_test",
        summary="about the same during intervention blocks",
        structured_data={},
    )
    # The test runs in one transaction, where every row gets the same time.
    await session.execute(
        text(
            "UPDATE experiment_results SET computed_at = computed_at - interval '1 minute' "
            "WHERE experiment_id = :id"
        ),
        {"id": str(row.experiment_id)},
    )
    await experiments.set_status(session, experiment_id=row.experiment_id, status="completed")
    await session.commit()

    assert (await tests_.get(session, experiment_id=row.experiment_id)).running
    assert await habit_tests.finish_if_due(session, noon(END))
    done = await tests_.get(session, experiment_id=row.experiment_id)
    assert (done.answer, done.status) == (rule.CHANGED, "completed")
    latest = await experiments.latest_results_by_kind(session, experiment_id=row.experiment_id)
    assert latest["controlled"].summary == habit_tests.PLAIN_ANSWERS[rule.CHANGED]


async def test_an_effect_of_known_size_is_found_and_stored_once(session: AsyncSession) -> None:
    row = await begin(session)
    values = living_by(row, effect=-5)
    await put(session, values)
    missed = START + timedelta(days=5)
    await habit_tests.mark_day(session, row, day=missed, missed=True, today=missed)

    # No answer before the end, whatever the data already says.
    assert not await habit_tests.finish_if_due(session, noon(END - timedelta(days=1)))
    running = await habit_tests.habit_test_status(session, END - timedelta(days=1))
    assert running.answer is None
    assert running.answer_with_numbers is None

    assert await habit_tests.finish_if_due(session, noon(END))
    done = await tests_.get(session, experiment_id=row.experiment_id)
    assert done.answer == rule.CHANGED
    assert done.status == "completed"
    assert done.finished_on == END
    assert done.rule_version == rule.RULE_VERSION
    assert done.result["days_missed"] == 1
    assert done.result["analytical_time"]["time_zone"] == "Europe/Berlin"
    expected = rule.judge(values, row.drawn_order, START)
    assert done.result["difference"] == pytest.approx(expected.difference)
    assert done.result["difference"] == pytest.approx(-5, abs=1.2)

    # Later data and a later run change nothing.
    await put(session, {END + timedelta(days=1): 90.0})
    assert not await habit_tests.finish_if_due(session, noon(END + timedelta(days=3)))
    assert (await tests_.get(session, experiment_id=row.experiment_id)).result == done.result
    results = await session.scalar(
        text("SELECT count(*) FROM experiment_results WHERE experiment_id = :id"),
        {"id": str(row.experiment_id)},
    )
    assert results == 1

    status = await habit_tests.habit_test_status(session, END + timedelta(days=1))
    assert status.side_today is None
    assert status.finished_on == END
    assert status.answer.startswith("Your test is over. It changed")
    assert not any(character.isdigit() for character in status.answer)
    assert SECRET not in status.answer
    assert "bpm lower" in status.answer_with_numbers


async def test_a_server_that_was_off_still_reads_the_device_of_the_test(
    session: AsyncSession,
) -> None:
    row = await begin(session)
    await put(session, living_by(row, effect=-5), source="old watch")
    after = {END + timedelta(days=n): 70.0 for n in range(60)}
    await put(session, after, source="new watch")
    assert await habit_tests.finish_if_due(session, noon(END + timedelta(days=60)))
    done = await tests_.get(session, experiment_id=row.experiment_id)
    assert done.answer == rule.CHANGED


async def test_without_an_effect_the_answer_says_what_could_have_been_seen(
    session: AsyncSession,
) -> None:
    row = await begin(session)
    await put(session, living_by(row, effect=0, seed=3))
    assert await habit_tests.finish_if_due(session, noon(END))
    done = await tests_.get(session, experiment_id=row.experiment_id)
    assert done.answer == rule.NO_CLEAR_DIFFERENCE
    assert "could have shown a difference of about" in habit_tests.answer_with_numbers(done)


async def test_too_few_days_is_its_own_answer_after_two_days_of_waiting(
    session: AsyncSession,
) -> None:
    row = await begin(session)
    values = living_by(row, effect=-5)
    await put(session, {day: v for day, v in values.items() if day < START + timedelta(days=8)})
    assert not await habit_tests.finish_if_due(session, noon(END))
    assert not await habit_tests.finish_if_due(session, noon(END + timedelta(days=1)))
    assert await habit_tests.finish_if_due(session, noon(END + timedelta(days=2)))
    done = await tests_.get(session, experiment_id=row.experiment_id)
    assert done.answer == rule.NOT_ENOUGH_DAYS
    assert done.finished_on == END + timedelta(days=2)
    assert any(stretch["with_value"] < stretch["possible"] for stretch in done.result["stretches"])


async def test_days_follow_the_saved_zone_over_a_clock_change(session: AsyncSession) -> None:
    changed = date(2026, 10, 25)
    zone = ZoneInfo("Europe/Berlin")
    edge = [
        # 03:59 still belongs to the day before, 04:00 to the day itself, on
        # the day the clock goes back as on any other.
        (datetime(2026, 10, 25, 3, 59, tzinfo=zone), changed - timedelta(days=1), 50.0),
        (datetime(2026, 10, 25, 4, 0, tzinfo=zone), changed, 60.0),
        (datetime(2026, 10, 26, 3, 59, tzinfo=zone), changed, 62.0),
    ]
    for at, _, value in edge:
        await put_at(session, at, value, metric="vital.hrv_sdnn")
    values = await habit_tests.daily_values(
        session, "vital.hrv_sdnn", changed - timedelta(days=3), changed + timedelta(days=3), BERLIN
    )
    assert values == {changed - timedelta(days=1): 50.0, changed: 61.0}


async def test_one_device_decides_and_two_are_never_averaged(session: AsyncSession) -> None:
    days = [START + timedelta(days=n) for n in range(10)]
    await put(session, dict.fromkeys(days, 60.0), source="watch")
    await put(session, dict.fromkeys(days[:4], 90.0), source="ring")
    values = await habit_tests.daily_values(session, RHR, START, END, BERLIN)
    assert values == dict.fromkeys(days, 60.0)


async def test_only_results_with_enough_days_can_be_chosen(session: AsyncSession) -> None:
    today = START
    noise = random.Random(2)
    before = [today - timedelta(days=n) for n in range(1, 41)]
    await put(session, {day: 60 + noise.gauss(0, 2) for day in before})
    await put(
        session,
        {day: 40 + noise.gauss(0, 5) for day in before[:12]},
        metric="vital.hrv_sdnn",
    )
    found = await habit_tests.choices(session, today, BERLIN)
    assert [(c.result.metric_id, c.days, c.enough) for c in found] == [
        (RHR, 32, True),
        ("vital.hrv_sdnn", 12, False),
    ]
    assert 1.5 < found[0].could_find < 4

    words = {"habit": SECRET, "label_with": SECRET, "label_without": "as usual"}
    with pytest.raises(habit_tests.HabitTestError, match="12 of the last 32"):
        await habit_tests.start(
            session,
            **words,
            outcome_metric_id="vital.hrv_sdnn",
            today=today,
            time_basis=BERLIN,
        )
    row = await habit_tests.start(
        session, **words, outcome_metric_id=RHR, today=today, time_basis=BERLIN
    )
    assert row.start_date == today + timedelta(days=1)
    assert row.could_find == found[0].could_find
    assert row.drawn_order in rule.DESIGN.orders
    with pytest.raises(habit_tests.AnotherTestRunsError):
        await habit_tests.start(
            session, **words, outcome_metric_id=RHR, today=today, time_basis=BERLIN
        )


async def test_the_export_holds_the_words_and_the_answer(session: AsyncSession) -> None:
    from storage.defaults import export_repository

    row = await begin(session)
    [running] = await export_repository().export_metric_json(session, metric="habit_tests")
    assert running["drawn_order"] is None
    await put(session, living_by(row, effect=-5))
    await habit_tests.mark_day(session, row, day=START, missed=True, today=START)
    await habit_tests.finish_if_due(session, noon(END))
    exported = (await export_repository().export_all_json(session))["habit_tests"]
    assert len(exported) == 1
    assert exported[0]["habit"] == SECRET
    assert exported[0]["drawn_order"] == ORDER
    assert exported[0]["missed_days"] == [START.isoformat()]
    assert exported[0]["answer"] == rule.CHANGED
    assert exported[0]["result"]["days_missed"] == 1
    as_csv = await export_repository().export_metric_csv(session, metric="habit_tests")
    assert SECRET in as_csv


async def test_the_routes_never_show_what_is_still_to_come(
    session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    from server.api import v2_habit_tests as api

    row = await begin(session)
    await put(session, living_by(row, effect=-5))
    now = {"day": START + timedelta(days=9)}

    async def clock(_session: AsyncSession) -> tuple[AnalyticalTime, date]:
        return BERLIN, now["day"]

    monkeypatch.setattr(api, "_clock", clock)
    listed = await api.list_habit_tests(session)
    [view] = listed.tests
    assert view.status == "running"
    assert (view.day_number, view.total_days) == (10, 32)
    assert view.last_day == END - timedelta(days=1)
    # Nine whole days, less the first day of the test and after each change.
    counted = [d for d in rule.counted_days(ORDER, START) if d < now["day"]]
    assert view.counted_with + view.counted_without == len(counted)
    # What comes next would let the person plan around it.
    assert all(side.first <= now["day"] for side in view.sides)
    assert view.answer is None
    assert view.result is None
    shown = view.model_dump_json()
    assert ORDER not in shown
    assert "difference" not in shown.replace('"result":null', "")

    marked = await api.mark_day_missed(row.experiment_id, now["day"], session)
    assert marked.today.missed
    taken_back = await api.unmark_day_missed(row.experiment_id, now["day"], session)
    assert not taken_back.today.missed

    now["day"] = END
    waiting = (await api.list_habit_tests(session)).tests[0]
    assert (waiting.status, waiting.today, waiting.day_number) == ("running", None, 33)
    await habit_tests.finish_if_due(session, noon(END))
    done = (await api.list_habit_tests(session)).tests[0]
    assert (done.status, done.answer) == ("finished", rule.CHANGED)
    assert done.result.one_in >= 20
    assert done.counted_with is None
    with pytest.raises(HTTPException) as late:
        await api.stop_habit_test(row.experiment_id, session)
    assert late.value.status_code == 409


async def test_a_look_through_the_old_analysis_is_refused(
    session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    from server.api import v2_experiments

    day = START + timedelta(days=9)

    async def today(_session: AsyncSession) -> date:
        return day

    monkeypatch.setattr(v2_experiments, "_today", today)
    row = await begin(session)
    with pytest.raises(HTTPException) as refused:
        await v2_experiments.analyze_experiment(row.experiment_id, session)
    assert refused.value.status_code == 409
    listed = await v2_experiments.get_experiment(row.experiment_id, session)
    assert listed.lever == "your own habit"
    # Ten days in, five of the sixteen sides are known.
    assert listed.design == ORDER[:5]
    assert [phase.start for phase in listed.calendar][-1] == START + timedelta(days=8)
    assert listed.progress.total_days == 32
