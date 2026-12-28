"""Idempotent SQL migration runner.

Discovers every ``db/migrations/*.sql`` file under a given directory,
applies the ones not yet recorded in the ``schema_migrations`` tracking
table, and records each successful apply atomically with the migration
DDL itself.

Design choices:

  * **One file = one migration.** Filenames sort alphabetically; the
    ``NNN_name.sql`` convention keeps numeric ordering well-formed.
  * **Tracking table is the source of truth.** A migration runs iff its
    filename is missing from ``schema_migrations``. We do NOT rely on
    ``IF NOT EXISTS`` per-statement to skip applied migrations — that
    would silently mask non-idempotent migrations (a future ``DROP
    COLUMN`` or data backfill). Idempotency inside a migration is a
    *defense-in-depth* habit, not the safety mechanism.
  * **Atomic per-migration transaction.** A failure inside one
    migration rolls back BOTH the DDL and the ``schema_migrations``
    insert, so re-running picks up exactly where it left off.
  * **Baseline-safe.** First run against an existing DB (where
    schema.sql has already been applied) creates ``schema_migrations``,
    finds it empty, and tries every migration. The existing migrations
    are written with ``IF NOT EXISTS`` / ``ADD COLUMN IF NOT EXISTS``,
    so they no-op on already-applied schema and end up tracked. After
    that first run, the table reflects reality.
  * **Edited applied migrations are noticed, not fatal.** Each row
    carries the sha256 of the file as it was applied. A tracked row
    with no checksum (applied before checksums existed) gets the
    current file's on the next run. A file whose checksum no longer
    matches is logged as an ERROR naming it and listed in
    :attr:`MigrationResult.checksum_mismatches`, and the run carries
    on: compose starts the api only after ``migrate`` completes, so
    failing here would take a live install down over a file that has
    already done its work. The recorded checksum is left in place so
    the alarm repeats on every run until someone acts on it.
  * **TimescaleDB's usage reports are off after every run.** The
    extension sends them to its maker from each database that has it.
    The setting is stored per database and a restored backup does not
    carry it, so this is not a numbered migration.

Driver choice: asyncpg directly, not SQLAlchemy. Migrations are SQL
files that often carry multiple statements (DO $$ ... $$ blocks,
CHECK constraints, indexes after CREATE TABLE). asyncpg's
``Connection.execute`` natively handles multi-statement SQL; the
SQLAlchemy ``text()`` wrapper does not consistently.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import quote, urlsplit

log = logging.getLogger("healthsave.db.migrate")


# The checksum column is added here, not by a numbered migration: the
# tracking table belongs to the runner, and a migration cannot describe the
# table that decides whether it runs.
_BOOTSTRAP_SQL = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    filename    TEXT PRIMARY KEY,
    applied_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
ALTER TABLE schema_migrations ADD COLUMN IF NOT EXISTS checksum TEXT;
"""
_FRESH_SQL = "SELECT to_regclass('public.devices') IS NULL AS fresh"
_LOCK_SQL = "SELECT pg_advisory_lock(753266010001)"
_UNLOCK_SQL = "SELECT pg_advisory_unlock(753266010001)"
_USAGE_REPORTS_SQL = """
SELECT current_database() AS name,
       current_setting('timescaledb.telemetry_level', true) AS level
FROM pg_extension WHERE extname = 'timescaledb'
"""
_USAGE_REPORTS_OFF_SQL = """
DO $$ BEGIN
    EXECUTE format('ALTER DATABASE %I SET timescaledb.telemetry_level = %L',
                   current_database(), 'off');
END $$
"""
# Template databases take no connections of their own: their reports never run.
_OTHER_DATABASES_SQL = """
SELECT datname AS other FROM pg_database
WHERE datallowconn AND NOT datistemplate AND datname <> current_database()
  AND has_database_privilege(datname, 'CONNECT')
ORDER BY datname
"""


def _log_notice(_connection: Any, message: Any) -> None:
    """What a migration reports about the data it changed (``RAISE NOTICE``)."""
    # 00000 is a RAISE; "already exists, skipping" and the like have their own codes.
    if getattr(message, "sqlstate", None) == "00000":
        log.info("%s", message.message)


@dataclass(frozen=True)
class MigrationResult:
    """Outcome of one :func:`apply_migrations` call.

    ``applied`` lists filenames that ran successfully in this invocation
    (and are now in ``schema_migrations``). ``skipped`` lists filenames
    that were already tracked before the call. ``checksum_mismatches``
    lists tracked filenames whose file changed after it was applied.
    ``usage_reports_on`` lists the databases whose usage reports to the
    maker of TimescaleDB this user may not turn off.
    """

    applied: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    checksum_mismatches: list[str] = field(default_factory=list)
    usage_reports_on: list[str] = field(default_factory=list)


class _Transaction(Protocol):
    async def __aenter__(self) -> Any: ...
    async def __aexit__(self, *exc_info: Any) -> Any: ...


class _Connection(Protocol):
    """Minimum surface migrate uses from an asyncpg.Connection.

    Tests substitute a recording double that satisfies this Protocol.
    """

    async def execute(self, query: str, *args: Any) -> Any: ...
    async def fetch(self, query: str, *args: Any) -> list[Any]: ...
    def transaction(self) -> _Transaction: ...
    async def close(self) -> None: ...


Connector = Callable[[str], Awaitable[_Connection]]
"""Callable that opens a connection to the given URL. ``asyncpg.connect``
matches this signature; tests inject a recording double."""


def list_migrations(migrations_dir: Path) -> list[Path]:
    """Return ``*.sql`` files in alphabetical (= numeric-prefix) order.

    A missing directory returns an empty list — running with no
    migrations on disk is a no-op, not an error.
    """
    if not migrations_dir.is_dir():
        return []
    return sorted(migrations_dir.glob("*.sql"))


def migration_checksum(path: Path) -> str:
    """sha256 of the migration file exactly as shipped (hex)."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _is_significant_sql_line(line: str) -> bool:
    stripped = line.strip()
    return bool(stripped) and not stripped.startswith("--")


def _migration_sql(path: Path) -> str:
    sql = path.read_text(encoding="utf-8")
    lines = sql.splitlines()
    first_sql = next(
        (index for index, line in enumerate(lines) if _is_significant_sql_line(line)),
        None,
    )
    last_sql = next(
        (
            index
            for index, line in reversed(list(enumerate(lines)))
            if _is_significant_sql_line(line)
        ),
        None,
    )

    if (
        first_sql is not None
        and last_sql is not None
        and lines[first_sql].strip().upper() == "BEGIN;"
        and lines[last_sql].strip().upper() == "COMMIT;"
    ):
        return "\n".join([*lines[:first_sql], *lines[first_sql + 1 : last_sql]]).strip()
    return sql.strip()


async def _default_connect(url: str) -> _Connection:  # pragma: no cover
    import asyncpg

    # SQLAlchemy uses 'postgresql+asyncpg://' but asyncpg.connect wants
    # 'postgresql://'. Normalize so callers can pass DATABASE_URL verbatim.
    normalized = url.replace("postgresql+asyncpg://", "postgresql://")
    return await asyncpg.connect(normalized)


_STARTUP_TIMEOUT = 60


async def _connect_at_startup(connect: Connector, url: str) -> _Connection:
    """Compose can restart the migration service before PostgreSQL accepts connections."""
    import asyncpg

    last_error = None
    try:
        async with asyncio.timeout(_STARTUP_TIMEOUT):
            while True:
                try:
                    return await connect(url)
                except (
                    OSError,
                    asyncpg.CannotConnectNowError,
                    asyncpg.ConnectionDoesNotExistError,
                ) as exc:
                    if last_error is None:
                        log.info(
                            "Waiting for the database to start (up to %s seconds).",
                            _STARTUP_TIMEOUT,
                        )
                    last_error = exc
                    await asyncio.sleep(1)
    except TimeoutError as exc:
        detail = f": {last_error}" if last_error else ""
        raise TimeoutError(f"Timed out waiting for the database{detail}") from exc


async def _execute_with_notices(conn: _Connection, sql: str) -> None:
    listen = getattr(conn, "add_log_listener", None)
    if listen is None:
        await conn.execute(sql)
        return
    listen(_log_notice)
    try:
        await conn.execute(sql)
        # asyncpg hands a notice over in the next turn of the event loop.
        await asyncio.sleep(0)
    finally:
        conn.remove_log_listener(_log_notice)  # type: ignore[attr-defined]


async def _usage_reports_off_here(conn: _Connection) -> list[str]:
    still_on = []
    for row in await conn.fetch(_USAGE_REPORTS_SQL):
        try:
            await conn.execute(_USAGE_REPORTS_OFF_SQL)
        except Exception as error:
            log.info("migrations: usage reports of %s not changed: %s", row["name"], error)
            if row["level"] not in (None, "off"):
                still_on.append(row["name"])
    return still_on


def _url_of(database_url: str, database: str) -> str:
    url = urlsplit(database_url)
    query = f"?{url.query}" if url.query else ""
    return f"{url.scheme}://{url.netloc}/{quote(database, safe='')}{query}"


async def _usage_reports_off(conn: _Connection, database_url: str, connect: Connector) -> list[str]:
    """Turn them off in every database of this server; return where that failed.

    Never raises: an install must start without it too.
    """
    still_on: list[str] = []
    try:
        still_on += await _usage_reports_off_here(conn)
        others = [row["other"] for row in await conn.fetch(_OTHER_DATABASES_SQL)]
    except Exception as error:
        log.warning("migrations: could not check the usage reports: %s", error)
        return still_on
    for name in others:
        try:
            other = await connect(_url_of(database_url, name))
            try:
                still_on += await _usage_reports_off_here(other)
            finally:
                await other.close()
        except Exception as error:
            log.info("migrations: could not check the usage reports of %s: %s", name, error)
    return still_on


async def apply_migrations(
    database_url: str,
    migrations_dir: Path,
    *,
    baseline: Path | None = None,
    connect: Connector | None = None,
) -> MigrationResult:
    """Apply every untracked migration under ``migrations_dir``.

    ``baseline`` is the full schema (``db/schema.sql``). It runs once, in
    one transaction, when the database has no ``devices`` table yet: an
    install that starts from the published images alone (no schema file
    mounted into the database's init folder) then gets the same schema a
    compose install gets from ``docker-entrypoint-initdb.d``. A database
    that already has the schema is never touched by it.

    Returns a :class:`MigrationResult` listing filenames applied + skipped.
    """
    connector = connect or _default_connect
    conn = await _connect_at_startup(connector, database_url)
    locked = False
    try:
        await conn.execute(_LOCK_SQL)
        locked = True
        if baseline is not None and baseline.is_file():
            fresh = await conn.fetch(_FRESH_SQL)
            if fresh and fresh[0]["fresh"]:
                log.info("migrations: empty database, applying baseline %s", baseline.name)
                async with conn.transaction():
                    await conn.execute(baseline.read_text(encoding="utf-8"))
        reports_on = await _usage_reports_off(conn, database_url, connector)
        await conn.execute(_BOOTSTRAP_SQL)
        rows = await conn.fetch("SELECT filename, checksum FROM schema_migrations")
        already_applied = {row["filename"]: row["checksum"] for row in rows}

        applied: list[str] = []
        skipped: list[str] = []
        mismatches: list[str] = []
        backfilled = 0
        for path in list_migrations(migrations_dir):
            checksum = migration_checksum(path)
            if path.name in already_applied:
                skipped.append(path.name)
                recorded = already_applied[path.name]
                if recorded is None:
                    await conn.execute(
                        "UPDATE schema_migrations SET checksum = $2 "
                        "WHERE filename = $1 AND checksum IS NULL",
                        path.name,
                        checksum,
                    )
                    backfilled += 1
                elif recorded != checksum:
                    mismatches.append(path.name)
                    log.error(
                        "MIGRATION CHECKSUM MISMATCH: %s was edited after it was applied "
                        "(recorded sha256 %s, file now %s). An applied migration must never "
                        "be edited: restore the file and put the change in a new migration. "
                        "Continuing; this file is not re-run.",
                        path.name,
                        recorded,
                        checksum,
                    )
                continue
            log.info("applying %s", path.name)
            sql = _migration_sql(path)
            async with conn.transaction():
                await _execute_with_notices(conn, sql)
                await conn.execute(
                    "INSERT INTO schema_migrations (filename, checksum) VALUES ($1, $2) "
                    "ON CONFLICT (filename) DO NOTHING",
                    path.name,
                    checksum,
                )
            applied.append(path.name)
        if backfilled:
            log.info("migrations: recorded checksums for %d already-applied file(s)", backfilled)
        if applied:
            log.info(
                "migrations: %d applied (%s), %d already up-to-date",
                len(applied),
                ", ".join(applied),
                len(skipped),
            )
        else:
            log.info("migrations: schema already up-to-date (%d tracked)", len(skipped))
        return MigrationResult(
            applied=applied,
            skipped=skipped,
            checksum_mismatches=mismatches,
            usage_reports_on=reports_on,
        )
    finally:
        if locked:
            await conn.execute(_UNLOCK_SQL)
        await conn.close()
