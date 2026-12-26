"""An upload locks the weeks it changes, not all of history (migration 042)."""

import asyncio
import json
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from contracts._base import Provenance
from contracts.observation import Observation
from normalization import normalize_apple_batch
from server.api.ingest import APPLE_HEALTHKIT_SOURCE_ID, _write_canonical_observations
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from storage.defaults import observation_repository
from storage.timescale import measurements
from storage.timescale.analysis import fetch_canonical_coverage, fetch_canonical_sources
from storage.timescale.homeassistant import TimescaleHealthSnapshotRepository

DATABASE_URL = os.getenv("E2E_DATABASE_URL")
WEEKS = 40
AUDIO = "environmental_audio_exposure"
STORED_HEART_RATE = "vital.heart_rate"
DEDICATED = {
    "heart_rate": 61,
    "heart_rate_variability": 40,
    "blood_oxygen": 97,
    "body_temperature": 36.6,
}
TABLES = {metric: metric for metric in DEDICATED} | {"heart_rate_variability": "hrv"}
pytestmark = [
    pytest.mark.e2e,
    pytest.mark.skipif(not DATABASE_URL, reason="requires the disposable e2e stack"),
]


def _sample(at, value):
    stamp = at.isoformat()
    return {
        "uuid": str(uuid4()),
        "date": stamp,
        "startDate": stamp,
        "endDate": stamp,
        "qty": value,
        "unit": "dBASPL",
        "source": "Synthetic Test Watch",
    }


async def _weeks_locked(session) -> dict[str, int]:
    rows = await session.execute(
        text(
            """
            SELECT hypertable_name, count(DISTINCT lock.relation)
              FROM pg_locks AS lock
              JOIN timescaledb_information.chunks AS chunk
                ON lock.relation = format('%I.%I', chunk_schema, chunk_name)::regclass
             WHERE lock.pid = pg_backend_pid()
             GROUP BY 1
            """
        )
    )
    return dict(rows.all())


async def _canonical(session, owner, metric, samples):
    await session.execute(
        text(
            """
            INSERT INTO canonical_observations (
                id, owner_id, metric_id, ontology_version, value_type, numeric_value,
                canonical_unit, interval_start, interval_end, source_id, source_record_uid,
                provenance, normalizer_id, normalizer_version, dedup_key
            )
            SELECT gen_random_uuid(), :owner, :metric, 'test', 'quantity', 63, 'dBASPL', at, at,
                   gen_random_uuid(), uid, '{}', 'apple_health', 'test', uid
              FROM unnest(CAST(:uids AS text[]), CAST(:times AS timestamptz[])) AS one(uid, at)
            """
        ),
        {
            "owner": owner,
            "metric": metric,
            "uids": [sample["uuid"] for sample in samples],
            "times": [datetime.fromisoformat(sample["date"]) for sample in samples],
        },
    )


async def _in_a_long_history(check):
    """Runs ``check`` in one open transaction over 40 weeks of data, then removes all of it."""
    engine = create_async_engine(DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://", 1))
    owner = uuid4()
    newest = datetime.now(UTC).replace(microsecond=0) - timedelta(days=30)
    times = [newest - timedelta(weeks=week) for week in range(WEEKS)]
    history = {
        metric: [_sample(at, value) for at in times]
        for metric, value in {**DEDICATED, AUDIO: 63}.items()
    }
    try:
        async with AsyncSession(engine) as session:
            device = await measurements._get_or_create_device(session, "Synthetic Test Watch")
            for metric, samples in history.items():
                await measurements._ingest_metric(session, device, metric, samples, owner_id=owner)
                await _canonical(session, owner, metric, samples)
            await session.commit()
            try:
                await check(session, owner, device, history)
            finally:
                await session.rollback()
                for table in ("canonical_observations", "quantity_samples", *TABLES.values()):
                    await session.execute(
                        text(f"DELETE FROM {table} WHERE owner_id = :owner"), {"owner": owner}
                    )
                await session.commit()
    finally:
        await engine.dispose()


async def _active(session, owner, table) -> int:
    counted = await session.execute(
        text(f"SELECT count(*) FROM {table} WHERE owner_id = :owner AND status = 'active'"),
        {"owner": owner},
    )
    return counted.scalar()


@pytest.mark.parametrize("metric", TABLES)
def test_a_deletion_locks_only_the_week_of_the_deleted_sample(metric):
    async def check(session, owner, device, history):
        gone = history[metric][20]["uuid"]
        assert (
            await measurements.mark_canonical_observations_superseded(
                session, owner_id=owner, uuids=[gone]
            )
            == 1
        )
        changed = await measurements.mark_v1_dedicated_superseded(
            session, owner_id=owner, uuids=[gone]
        )
        assert {table: n for table, n in changed.items() if n} == {TABLES[metric]: 1}
        assert await _weeks_locked(session) == {"canonical_observations": 1, TABLES[metric]: 1}
        assert await _active(session, owner, TABLES[metric]) == WEEKS - 1
        assert await _active(session, owner, "canonical_observations") == 5 * WEEKS - 1

    asyncio.run(_in_a_long_history(check))


@pytest.mark.parametrize("metric", TABLES)
def test_a_revised_sample_locks_only_its_own_week(metric):
    async def check(session, owner, device, history):
        revised = {**history[metric][20], "uuid": str(uuid4()), "qty": DEDICATED[metric] + 1}
        await measurements._ingest_metric(session, device, metric, [revised], owner_id=owner)
        assert await _weeks_locked(session) == {TABLES[metric]: 1}
        rows = await session.execute(
            text(
                f"SELECT source_uuid::text, status FROM {TABLES[metric]} "
                "WHERE owner_id = :owner AND time = :at"
            ),
            {"owner": owner, "at": datetime.fromisoformat(revised["date"])},
        )
        assert dict(rows.all()) == {
            history[metric][20]["uuid"]: "superseded",
            revised["uuid"]: "active",
        }

    asyncio.run(_in_a_long_history(check))


def test_a_deleted_amount_locks_only_its_own_week():
    async def check(session, owner, device, history):
        gone = history[AUDIO][20]["uuid"]
        await measurements.delete_quantity_projections(
            session, owner_id=owner, metric=AUDIO, uuids=[gone]
        )
        assert await _weeks_locked(session) == {"quantity_samples": 1}
        left = await session.execute(
            text("SELECT source_uuid FROM quantity_samples WHERE owner_id = :owner"),
            {"owner": owner},
        )
        assert set(left.scalars()) == {sample["uuid"] for sample in history[AUDIO]} - {gone}

    asyncio.run(_in_a_long_history(check))


def test_the_readiness_page_reads_all_of_history_and_keeps_no_week_locked():
    async def check(session, owner, device, history):
        whole = await session.execute(
            text(
                """
                SELECT metric_id, count(*),
                       count(DISTINCT (interval_start AT TIME ZONE 'UTC')::date),
                       min(interval_start), max(interval_start), max(created_at)
                  FROM canonical_observations
                 WHERE owner_id = :owner AND status = 'active'
                 GROUP BY 1 ORDER BY 1
                """
            ),
            {"owner": owner},
        )
        expected = [tuple(row) for row in whole.all()]
        await session.execute(
            text(
                """
                UPDATE canonical_observations SET aggregation_scope = 'interval_component'
                 WHERE owner_id = :owner
                """
            ),
            {"owner": owner},
        )
        await session.commit()
        coverage = await fetch_canonical_coverage(session, owner_id=owner)
        assert [tuple(row.values()) for row in coverage] == expected
        sources = await fetch_canonical_sources(session, owner_id=owner)
        assert [(row["source_plugin_id"], row["observation_count"]) for row in sources] == [
            (None, 5 * WEEKS)
        ]
        assert await _weeks_locked(session) == {}

    asyncio.run(_in_a_long_history(check))


async def _let_weeks_be_compressed(session, table):
    await session.execute(
        text(
            f"""
            ALTER TABLE {table} SET (timescaledb.compress,
                timescaledb.compress_segmentby = 'owner_id', timescaledb.compress_orderby = 'time')
            """
        )
    )


async def _week_of(session, owner, table, at) -> str:
    name = await session.execute(
        text(
            f"SELECT tableoid::regclass::text FROM {table} WHERE owner_id = :owner AND time = :at"
        ),
        {"owner": owner, "at": datetime.fromisoformat(at)},
    )
    return name.scalar()


async def _compress(session, week):
    await session.execute(text("SELECT compress_chunk(CAST(:week AS regclass))"), {"week": week})


async def _delete_one(session, owner, metric, uuid):
    """Deletes a reading the way an upload does."""
    if metric == AUDIO:
        await measurements.delete_quantity_projections(
            session, owner_id=owner, metric=metric, uuids=[uuid]
        )
    else:
        await measurements.mark_v1_dedicated_superseded(session, owner_id=owner, uuids=[uuid])


async def _uuids_left(session, owner, metric) -> set[str]:
    table = TABLES.get(metric, "quantity_samples")
    status = "" if metric == AUDIO else " AND status = 'active'"
    left = await session.execute(
        text(f"SELECT CAST(source_uuid AS text) FROM {table} WHERE owner_id = :owner{status}"),
        {"owner": owner},
    )
    return set(left.scalars())


@pytest.mark.parametrize("moved", [False, True], ids=["in place", "moved to public"])
@pytest.mark.parametrize("metric", [*TABLES, AUDIO])
def test_a_deletion_reaches_a_week_the_owner_compressed(metric, moved):
    async def check(session, owner, device, history):
        table = TABLES.get(metric, "quantity_samples")
        gone = history[metric][20]
        await _let_weeks_be_compressed(session, table)
        week = await _week_of(session, owner, table, gone["date"])
        await _compress(session, week)
        if moved:
            await session.execute(text(f"ALTER TABLE {week} SET SCHEMA public"))
        await _delete_one(session, owner, metric, gone["uuid"])
        assert await _uuids_left(session, owner, metric) == {
            sample["uuid"] for sample in history[metric]
        } - {gone["uuid"]}

    asyncio.run(_in_a_long_history(check))


@pytest.mark.parametrize("metric", ["heart_rate", AUDIO])
def test_a_deletion_waits_for_a_week_that_is_being_compressed(metric):
    async def check(session, owner, device, history):
        table = TABLES.get(metric, "quantity_samples")
        gone = history[metric][20]
        await _let_weeks_be_compressed(session, table)
        week = await _week_of(session, owner, table, gone["date"])
        await session.commit()
        upload = (await session.execute(text("SELECT pg_backend_pid()"))).scalar()
        async with AsyncSession(session.bind) as job, AsyncSession(session.bind) as watch:
            await job.execute(text(f"LOCK TABLE {week} IN EXCLUSIVE MODE"))
            deletion = asyncio.create_task(_delete_one(session, owner, metric, gone["uuid"]))
            waits = text("SELECT cardinality(pg_blocking_pids(:upload)) > 0")
            async with asyncio.timeout(30):
                while not (await watch.execute(waits, {"upload": upload})).scalar():
                    assert not deletion.done()
                    await asyncio.sleep(0.05)
            await _compress(job, week)
            await job.commit()
            await asyncio.wait_for(deletion, 30)
            left = await _uuids_left(session, owner, metric)
            await session.rollback()
            await job.execute(
                text("SELECT decompress_chunk(CAST(:week AS regclass))"), {"week": week}
            )
            await job.execute(text(f"ALTER TABLE {table} SET (timescaledb.compress = false)"))
            await job.commit()
        assert left == {sample["uuid"] for sample in history[metric]} - {gone["uuid"]}

    asyncio.run(_in_a_long_history(check))


def test_a_deleted_amount_unpacks_only_its_own_time_of_a_compressed_week():
    async def check(session, owner, device, history):
        gone = history[AUDIO][20]
        week = await _week_of(session, owner, "quantity_samples", gone["date"])
        await session.execute(
            text(
                """
                INSERT INTO quantity_samples (time, device_id, metric_name, value, unit, source_id,
                                              source_uuid, owner_id)
                SELECT edge.range_start + n * interval '1 minute', device_id, metric_name, value,
                       unit, source_id, 'filler ' || n, owner_id
                  FROM quantity_samples
                  JOIN timescaledb_information.chunks AS edge
                    ON format('%I.%I', chunk_schema, chunk_name)::regclass = CAST(:week AS regclass)
                 CROSS JOIN generate_series(1, 9000) AS n
                 WHERE owner_id = :owner AND source_uuid = :gone
                ON CONFLICT DO NOTHING
                """
            ),
            {"owner": owner, "gone": gone["uuid"], "week": week},
        )
        await _let_weeks_be_compressed(session, "quantity_samples")
        await _compress(session, week)
        await session.execute(
            text("SET LOCAL timescaledb.max_tuples_decompressed_per_dml_transaction = 3000")
        )
        await _delete_one(session, owner, AUDIO, gone["uuid"])
        assert gone["uuid"] not in await _uuids_left(session, owner, AUDIO)

    asyncio.run(_in_a_long_history(check))


async def _old_readings(session, owner, times, metric="heart_rate") -> tuple[list[dict], int]:
    """Readings sent without ids by an old iPhone app, and the number of its kept upload."""
    old = [{"date": at.isoformat(), "qty": 70, "source": "W"} for at in times]
    kept = {"metric": metric, "batch_index": 0, "total_batches": 1, "samples": old[:1]}
    upload = await session.execute(
        text(
            """
            INSERT INTO raw_ingestion_log (source_type, raw_payload)
            VALUES ('apple_health', CAST(:payload AS jsonb)) RETURNING id
            """
        ),
        {"payload": json.dumps(kept)},
    )
    upload = upload.scalar()
    for n in range(0, len(old), 1000):
        await _write_canonical_observations(
            session,
            metric=metric,
            samples=old[n : n + 1000],
            owner_id=owner,
            raw_log_id=upload,
        )
    return old, upload


async def _write_named(session, owner, upload, readings):
    await _write_canonical_observations(
        session,
        metric="heart_rate",
        samples=readings,
        owner_id=owner,
        raw_log_id=upload,
        schema_version=2,
    )


async def _send_again_with_ids(session, owner, upload, readings):
    named = [
        reading | {"uuid": str(uuid4()), "startDate": reading["date"], "endDate": reading["date"]}
        for reading in readings
    ]
    await _write_named(session, owner, upload, named)


_BY_PERSON = """timescaledb.compress, timescaledb.compress_segmentby = 'owner_id',
                timescaledb.compress_orderby = 'interval_start'"""
_AS_TIMESCALE_CHOOSES = "timescaledb.compress"


async def _compress_second_table(
    session, owner, newest, weeks_back, settings=_BY_PERSON
) -> list[str]:
    """Compresses these weeks of the second table and gives their names."""
    await session.execute(text(f"ALTER TABLE canonical_observations SET ({settings})"))
    names = []
    for back in weeks_back:
        name = await session.execute(
            text(
                """
                SELECT DISTINCT tableoid::regclass::text FROM canonical_observations
                 WHERE owner_id = :owner AND interval_start >= :start
                   AND interval_start < CAST(:start AS timestamptz) + interval '7 days'
                """
            ),
            {"owner": owner, "start": newest - timedelta(weeks=back)},
        )
        names.append(name.scalar_one())
        await _compress(session, names[-1])
    await session.execute(text(f"SET LOCAL {_UNPACK_LIMIT} = 3000"))
    return names


_UNPACK_LIMIT = "timescaledb.max_tuples_decompressed_per_dml_transaction"


async def _switched_off(session, owner) -> int:
    counted = await session.execute(
        text(
            "SELECT count(*) FROM canonical_observations "
            "WHERE owner_id = :owner AND status = 'superseded'"
        ),
        {"owner": owner},
    )
    return counted.scalar()


async def _start_of_week(session, history) -> datetime:
    """When a week of the second table begins that already holds readings."""
    start = await session.execute(
        text(
            """
            SELECT range_start FROM timescaledb_information.chunks
             WHERE hypertable_name = 'canonical_observations'
               AND range_start <= :at AND range_end > :at
            """
        ),
        {"at": datetime.fromisoformat(history["heart_rate"][20]["date"])},
    )
    return start.scalar_one()


async def _unpack_limit(session) -> str:
    return (await session.execute(text(f"SHOW {_UNPACK_LIMIT}"))).scalar()


async def _loose_rows(session, week) -> int:
    """ONLY reads the rows of a week that are not packed."""
    return (await session.execute(text(f"SELECT count(*) FROM ONLY {week}"))).scalar()


@pytest.mark.parametrize(
    "settings", [_BY_PERSON, _AS_TIMESCALE_CHOOSES], ids=["by person", "default settings"]
)
def test_a_reading_sent_again_finds_its_old_row_in_a_large_compressed_week(settings):
    """A compressed week can hold more rows than TimescaleDB unpacks for one statement."""

    async def check(session, owner, device, history):
        newest = await _start_of_week(session, history)
        times = [newest + timedelta(seconds=30 * n) for n in range(9000)]
        old, upload = await _old_readings(session, owner, times)
        await _compress_second_table(session, owner, newest, [0], settings)
        await _send_again_with_ids(session, owner, upload, [old[0], old[-1]])
        assert await _switched_off(session, owner) == 2
        assert await _unpack_limit(session) == "3000"

    asyncio.run(_in_a_long_history(check))


async def _two_full_weeks(session, owner, newest) -> None:
    """Many heart rate readings with ids, and a year before them a week with fewer.

    TimescaleDB leaves a pack closed when its smallest and largest metric tell that it holds
    no heart rate. Under the name the server stores, no pack of these readings stays closed.
    """
    for back, many in ((0, 9000), (52, 2000)):
        start = newest - timedelta(weeks=back, minutes=-2)
        full = [_sample(start + timedelta(weeks=1) * 0.95 * n / many, 63) for n in range(many)]
        await _canonical(session, owner, STORED_HEART_RATE, full)


@pytest.mark.parametrize(
    "settings", [_BY_PERSON, _AS_TIMESCALE_CHOOSES], ids=["by person", "default settings"]
)
def test_the_rest_of_an_upload_still_writes_after_many_rows_were_unpacked(settings):
    """TimescaleDB counts the unpacked rows of each statement, not of the whole upload."""

    async def check(session, owner, device, history):
        newest = await _start_of_week(session, history)
        await _two_full_weeks(session, owner, newest)
        times = [newest + timedelta(hours=6 * n, seconds=1) for n in range(28)]
        old, upload = await _old_readings(session, owner, times)
        last_year = [at - timedelta(weeks=52) for at in times[:2]]
        named = [_sample(at, 70) | {"writerBundleId": "com.example.watch"} for at in last_year]
        for sample in named:
            sample["unit"] = "count/min"
        await _write_named(session, owner, upload, named)
        week, before = await _compress_second_table(session, owner, newest, [0, 52], settings)
        await _send_again_with_ids(session, owner, upload, old)
        assert await _loose_rows(session, week) >= 9000 + 2 * len(old)
        assert await _loose_rows(session, before) == 0

        await _write_named(session, owner, upload, named)
        assert await _loose_rows(session, before) > 0
        deleted = await measurements.mark_canonical_observations_superseded(
            session, owner_id=owner, uuids=[named[0]["uuid"]]
        )
        assert deleted == 1
        assert await _switched_off(session, owner) == 28 + 1

    asyncio.run(_in_a_long_history(check))


def _readings(owner, upload, metric, unit, times, value) -> list[Observation]:
    """What an upload of this metric with ids brings to the second table."""
    samples = [_sample(at, value) | {"unit": unit, "source": "W"} for at in times]
    return normalize_apple_batch(
        {"metric": metric, "samples": samples, "schema_version": 2},
        source_id=APPLE_HEALTHKIT_SOURCE_ID,
        provenance=Provenance(
            source_plugin_id="apple_healthkit",
            sdk_version="1.0.0",
            captured_at=datetime.now(UTC),
            raw_payload_ref=str(upload),
        ),
        owner_id=owner,
    ).observations


@pytest.mark.parametrize("fails", [False, True], ids=["all goes well", "one change fails"])
def test_two_metrics_are_repaired_together_or_not_at_all(fails):
    async def check(session, owner, device, history):
        newest = await _start_of_week(session, history)
        await _two_full_weeks(session, owner, newest)
        times = [
            newest - timedelta(weeks=back) + timedelta(hours=74, seconds=1) for back in (52, 0)
        ]
        _, upload = await _old_readings(session, owner, times)
        await _old_readings(session, owner, times, "resting_heart_rate")
        weeks = await _compress_second_table(session, owner, newest, [52, 0])
        if fails:
            await _refuse_the_last_change(session, owner)
        both = [
            reading
            for metric in ("heart_rate", "resting_heart_rate")
            for reading in _readings(owner, upload, metric, "count/min", times, 70)
        ]
        attempt = await session.begin_nested()
        if fails:
            with pytest.raises(DBAPIError, match="refused by the test"):
                await observation_repository().insert_many(session, both)
            await attempt.rollback()
        else:
            await observation_repository().insert_many(session, both)
        assert await _switched_off(session, owner) == (0 if fails else 4)
        assert await _unpack_limit(session) == "3000"
        loose = [await _loose_rows(session, week) for week in weeks]
        assert loose == [0, 0] if fails else all(loose)

    asyncio.run(_in_a_long_history(check))


async def _refuse_the_last_change(session, owner) -> None:
    """The database refuses the fourth of four switched off rows."""
    for statement in (
        "CREATE SEQUENCE refused_change",
        """
        CREATE FUNCTION refuse_the_last_change() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF nextval('refused_change') = 4 THEN RAISE EXCEPTION 'refused by the test'; END IF;
            RETURN NEW;
        END $$
        """,
        """
        CREATE TRIGGER refuse_the_last_change BEFORE UPDATE ON canonical_observations
           FOR EACH ROW WHEN (NEW.status = 'superseded')
           EXECUTE FUNCTION refuse_the_last_change()
        """,
    ):
        await session.execute(text(statement))


def test_readings_sent_again_leave_the_compressed_weeks_between_them_packed():
    """An upload of a rare metric spans years: only the time of its readings is unpacked."""

    async def check(session, owner, device, history):
        newest = await _start_of_week(session, history)
        with_a_reading, between = [0, 52, 104], 26
        weeks_back = [*with_a_reading, between]
        for back in weeks_back:
            start = newest - timedelta(weeks=back)
            full = [_sample(start + timedelta(minutes=3 * n), 63) for n in range(3000)]
            await _canonical(session, owner, STORED_HEART_RATE, full)
        times = [newest - timedelta(weeks=back) + timedelta(hours=74) for back in with_a_reading]
        old, upload = await _old_readings(session, owner, [at.replace(second=1) for at in times])
        weeks = await _compress_second_table(session, owner, newest, weeks_back)
        await _send_again_with_ids(session, owner, upload, old)
        assert await _switched_off(session, owner) == 3
        unpacked = []
        for week in weeks:
            unpacked.append(await _loose_rows(session, week))
        assert unpacked[-1] == 0
        assert all(0 < rows <= 1001 for rows in unpacked[:-1]), unpacked

    asyncio.run(_in_a_long_history(check))


@pytest.mark.parametrize("day", ["0001-01-01", "9999-12-31"])
def test_a_reading_at_the_edge_of_the_calendar_does_not_stop_deletions(day):
    async def check(session, owner, device, history):
        for table, time in (("heart_rate", "time"), ("canonical_observations", "interval_start")):
            columns = await session.execute(
                text(
                    """
                    SELECT string_agg(quote_ident(column_name), ', ')
                      FROM information_schema.columns
                     WHERE table_schema = 'public' AND table_name = :table
                       AND column_name NOT IN ('id', 'interval_start', 'interval_end', 'time')
                       AND is_generated = 'NEVER' AND is_identity = 'NO'
                    """
                ),
                {"table": table},
            )
            rest = columns.scalar()
            own = "time" if table == "heart_rate" else "id, interval_start, interval_end"
            new = ":day" if table == "heart_rate" else "gen_random_uuid(), :day, :day"
            await session.execute(
                text(
                    f"INSERT INTO {table} ({own}, {rest}) SELECT {new}, {rest} FROM {table} "
                    f"WHERE owner_id = :owner ORDER BY {time} LIMIT 1".replace(
                        ":day", f"'{day} 12:00+00'"
                    )
                ),
                {"owner": owner},
            )
        gone = history["heart_rate"][20]["uuid"]
        changed = await measurements.mark_v1_dedicated_superseded(
            session, owner_id=owner, uuids=[gone]
        )
        assert changed["heart_rate"] == 1
        assert await fetch_canonical_sources(session, owner_id=owner)

    asyncio.run(_in_a_long_history(check))


def test_home_assistant_reads_only_the_weeks_it_shows():
    async def check(session, owner, device, history):
        repository = TimescaleHealthSnapshotRepository(owner)
        await repository.fetch_snapshots_by_source(session)
        await repository._latest_quantity_value(session, "resting_heart_rate", 7 * 24)
        locked = await _weeks_locked(session)
        assert {table: weeks for table, weeks in locked.items() if weeks > 7} == {}

    asyncio.run(_in_a_long_history(check))


def test_the_heart_dashboard_reads_only_the_weeks_it_shows():
    path = Path(__file__).resolve().parents[2] / "deploy/grafana/dashboards/heart.json"
    dashboard = json.loads(path.read_text())
    queries = [target["rawSql"] for panel in dashboard["panels"] for target in panel["targets"]]
    queries += [variable["query"] for variable in dashboard["templating"]["list"]]
    heart = [query for query in queries if "LIMIT 1" in query or "DISTINCT source_id" in query]
    assert len(heart) == 3

    async def check(session, owner, device, history):
        connection = await session.connection()
        for query in heart:
            query = query.replace("$__timeFilter(time)", "time > now() - interval '30 days'")
            query = query.replace("$person", "00000000-0000-0000-0000-000000000001")
            await connection.exec_driver_sql(query.replace("($device)", "(1)"))
        locked = await _weeks_locked(session)
        assert {table: weeks for table, weeks in locked.items() if weeks > 7} == {}

    asyncio.run(_in_a_long_history(check))
