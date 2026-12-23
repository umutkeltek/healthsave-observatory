-- 039_habit_tests.sql
--
-- A fair test of one habit, in the person's own words.
--
-- Each row belongs to one row in `experiments`, which holds the status and the
-- order of the days as A/B text, so that an older version still lists the test.
-- This table is what decides the answer: the words, the result chosen before
-- the start, the order as it was drawn, and the rule it is judged by.
--
-- `missed_days` holds the days the person marked "I did not manage it". They
-- are counted all the same and shown with the answer.
-- `answer`, `result` and `rule_version` are written once. A later rule never
-- changes an old answer.
--
-- Additive only: one new table; no existing table or row changes.
BEGIN;

CREATE TABLE IF NOT EXISTS habit_tests (
    experiment_id      UUID PRIMARY KEY REFERENCES experiments(id) ON DELETE CASCADE,
    owner_id           UUID NOT NULL DEFAULT '00000000-0000-0000-0000-000000000001',
    habit              TEXT NOT NULL CHECK (char_length(habit) BETWEEN 1 AND 200),
    label_with         TEXT NOT NULL CHECK (char_length(label_with) BETWEEN 1 AND 200),
    label_without      TEXT NOT NULL CHECK (char_length(label_without) BETWEEN 1 AND 200),
    outcome_metric_id  TEXT NOT NULL,
    start_date         DATE NOT NULL,
    drawn_order        TEXT NOT NULL,
    drawn_at           TIMESTAMPTZ NOT NULL DEFAULT now(),
    rule_version       TEXT NOT NULL,
    could_find         DOUBLE PRECISION,
    missed_days        DATE[] NOT NULL DEFAULT '{}',
    ended_at           TIMESTAMPTZ,
    finished_on        DATE,
    answer             TEXT CHECK (answer IN ('changed', 'no_clear_difference', 'not_enough_days')),
    result             JSONB,
    CHECK ((answer IS NULL) = (result IS NULL)),
    CHECK ((answer IS NULL) = (finished_on IS NULL)),
    CHECK (answer IS NULL OR ended_at IS NOT NULL)
);

-- One test at a time, also when two requests arrive together.
CREATE UNIQUE INDEX IF NOT EXISTS uq_habit_tests_one_running
    ON habit_tests (owner_id) WHERE ended_at IS NULL;

COMMIT;
