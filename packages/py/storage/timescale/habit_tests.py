"""Rows of ``habit_tests`` (migration 039): a fair test of one habit.

Each test also has a row in ``experiments``, so that older versions list it. The
rule is ``analysis.statistical.habit_test`` and the flow ``analysis.habit_tests``;
this module only reads and writes. The caller owns the session and commits.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any
from uuid import UUID, uuid4

from contracts._base import DEFAULT_OWNER_ID, DEFAULT_WORKSPACE_ID
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from storage.ports import OWN_HABIT
from storage.timescale.experiments import default_repository as experiments


@dataclass(frozen=True, slots=True)
class HabitTestRow:
    experiment_id: UUID
    habit: str
    label_with: str
    label_without: str
    outcome_metric_id: str
    start_date: date
    drawn_order: str
    drawn_at: datetime
    rule_version: str
    could_find: float | None
    missed_days: tuple[date, ...]
    ended_at: datetime | None
    finished_on: date | None
    answer: str | None
    result: dict[str, Any] | None
    status: str

    @property
    def stopped(self) -> bool:
        # A version before 1.8 stops a test in `experiments` alone.
        return self.answer is None and (self.ended_at is not None or self.status == "abandoned")

    @property
    def running(self) -> bool:
        return self.answer is None and not self.stopped


class HabitTestNotSavedError(RuntimeError):
    """The start could not be written. Says nothing about the person's words."""


_COLUMNS = (
    "h.experiment_id, h.habit, h.label_with, h.label_without, h.outcome_metric_id, "
    "h.start_date, h.drawn_order, h.drawn_at, h.rule_version, h.could_find, h.missed_days, "
    "h.ended_at, h.finished_on, h.answer, h.result, e.status"
)
_FROM = "FROM habit_tests h JOIN experiments e ON e.id = h.experiment_id"


def _from_row(row: Any) -> HabitTestRow:
    result = row.result
    return HabitTestRow(
        experiment_id=row.experiment_id,
        habit=row.habit,
        label_with=row.label_with,
        label_without=row.label_without,
        outcome_metric_id=row.outcome_metric_id,
        start_date=row.start_date,
        drawn_order=row.drawn_order,
        drawn_at=row.drawn_at,
        rule_version=row.rule_version,
        could_find=row.could_find,
        missed_days=tuple(sorted(row.missed_days or ())),
        ended_at=row.ended_at,
        finished_on=row.finished_on,
        answer=row.answer,
        result=json.loads(result) if isinstance(result, str) else result,
        status=row.status,
    )


class TimescaleHabitTestRepository:
    async def start(
        self,
        session: AsyncSession,
        *,
        habit: str,
        label_with: str,
        label_without: str,
        outcome_metric_id: str,
        start_date: date,
        drawn_order: str,
        block_days: int,
        rule_version: str,
        could_find: float | None,
        owner_id: UUID = DEFAULT_OWNER_ID,
        workspace_id: UUID = DEFAULT_WORKSPACE_ID,
    ) -> HabitTestRow | None:
        """Write a new test, or return None while another one runs."""
        experiment_id = uuid4()
        try:
            await session.execute(
                text(
                    """
                    UPDATE habit_tests h SET ended_at = now()
                      FROM experiments e
                     WHERE e.id = h.experiment_id AND h.owner_id = :owner_id
                       AND h.ended_at IS NULL AND e.status = 'abandoned'
                    """
                ),
                {"owner_id": str(owner_id)},
            )
            # One statement, so a refused test leaves no experiment behind. The
            # foreign key is checked when the statement ends.
            await session.execute(
                text(
                    """
                    WITH started AS (
                      INSERT INTO habit_tests (
                        experiment_id, owner_id, habit, label_with, label_without,
                        outcome_metric_id, start_date, drawn_order, rule_version, could_find
                      )
                      VALUES (
                        :experiment_id, :owner_id, :habit, :label_with, :label_without,
                        :outcome_metric_id, :start_date, :drawn_order, :rule_version, :could_find
                      )
                      ON CONFLICT (owner_id) WHERE ended_at IS NULL DO NOTHING
                      RETURNING experiment_id, owner_id, outcome_metric_id, start_date, drawn_order
                    )
                    INSERT INTO experiments (
                      id, owner_id, workspace_id, lever_metric_id, outcome_metric_id,
                      design, block_days, start_date
                    )
                    SELECT experiment_id, owner_id, :workspace_id, :lever, outcome_metric_id,
                           drawn_order, :block_days, start_date
                      FROM started
                    """
                ),
                {
                    "experiment_id": str(experiment_id),
                    "owner_id": str(owner_id),
                    "workspace_id": str(workspace_id),
                    "habit": habit,
                    "label_with": label_with,
                    "label_without": label_without,
                    "outcome_metric_id": outcome_metric_id,
                    "start_date": start_date,
                    "drawn_order": drawn_order,
                    "block_days": block_days,
                    "rule_version": rule_version,
                    "could_find": could_find,
                    "lever": OWN_HABIT,
                },
            )
        except DBAPIError as error:
            # The error text repeats the values that were sent, and the habit is
            # private: it must not reach a log.
            reason = type(error.orig).__name__
            raise HabitTestNotSavedError(f"the habit test was not saved ({reason})") from None
        return await self.get(session, experiment_id=experiment_id, owner_id=owner_id)

    async def get(
        self,
        session: AsyncSession,
        *,
        experiment_id: UUID,
        owner_id: UUID = DEFAULT_OWNER_ID,
    ) -> HabitTestRow | None:
        result = await session.execute(
            text(
                f"SELECT {_COLUMNS} {_FROM} "
                "WHERE h.experiment_id = :experiment_id AND h.owner_id = :owner_id"
            ),
            {"experiment_id": str(experiment_id), "owner_id": str(owner_id)},
        )
        row = result.first()
        return _from_row(row) if row is not None else None

    async def list(
        self,
        session: AsyncSession,
        *,
        owner_id: UUID = DEFAULT_OWNER_ID,
        limit: int = 100,
    ) -> list[HabitTestRow]:
        """Newest first."""
        result = await session.execute(
            text(
                f"SELECT {_COLUMNS} {_FROM} WHERE h.owner_id = :owner_id "
                "ORDER BY h.drawn_at DESC LIMIT :limit"
            ),
            {"owner_id": str(owner_id), "limit": limit},
        )
        return [_from_row(row) for row in result.fetchall()]

    async def mark_day(
        self,
        session: AsyncSession,
        *,
        experiment_id: UUID,
        day: date,
        missed: bool,
        owner_id: UUID = DEFAULT_OWNER_ID,
    ) -> bool:
        """Set or take back "I did not manage it". False once the test has ended."""
        changed = (
            "CASE WHEN :day = ANY(missed_days) THEN missed_days "
            "ELSE array_append(missed_days, :day) END"
            if missed
            else "array_remove(missed_days, :day)"
        )
        result = await session.execute(
            text(
                f"""
                UPDATE habit_tests SET missed_days = {changed}
                 WHERE experiment_id = :experiment_id AND owner_id = :owner_id
                   AND ended_at IS NULL
                RETURNING experiment_id
                """
            ),
            {"experiment_id": str(experiment_id), "owner_id": str(owner_id), "day": day},
        )
        return result.first() is not None

    async def _end(
        self,
        session: AsyncSession,
        *,
        experiment_id: UUID,
        owner_id: UUID,
        status: str,
        finished_on: date | None = None,
        answer: str | None = None,
        result: dict[str, Any] | None = None,
    ) -> bool:
        """End a running test. False when it had already ended, by whatever way."""
        ended = await session.execute(
            text(
                """
                UPDATE habit_tests h
                   SET ended_at = now(), finished_on = :finished_on, answer = :answer,
                       result = CAST(:result AS JSONB)
                  FROM experiments e
                 WHERE e.id = h.experiment_id AND e.status <> 'abandoned'
                   AND h.experiment_id = :experiment_id AND h.owner_id = :owner_id
                   AND h.ended_at IS NULL
                RETURNING h.experiment_id
                """
            ),
            {
                "experiment_id": str(experiment_id),
                "owner_id": str(owner_id),
                "finished_on": finished_on,
                "answer": answer,
                "result": None if result is None else json.dumps(result),
            },
        )
        if ended.first() is None:
            return False
        await experiments.set_status(
            session, experiment_id=experiment_id, status=status, owner_id=owner_id
        )
        return True

    async def stop(
        self,
        session: AsyncSession,
        *,
        experiment_id: UUID,
        owner_id: UUID = DEFAULT_OWNER_ID,
    ) -> bool:
        return await self._end(
            session, experiment_id=experiment_id, owner_id=owner_id, status="abandoned"
        )

    async def finish(
        self,
        session: AsyncSession,
        *,
        experiment_id: UUID,
        finished_on: date,
        answer: str,
        result: dict[str, Any],
        owner_id: UUID = DEFAULT_OWNER_ID,
    ) -> bool:
        """Store the answer, once."""
        return await self._end(
            session,
            experiment_id=experiment_id,
            owner_id=owner_id,
            status="completed",
            finished_on=finished_on,
            answer=answer,
            result=result,
        )


default_repository = TimescaleHabitTestRepository()
