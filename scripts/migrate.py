"""CLI wrapper around :func:`db.migrate.apply_migrations`.

Run from a shell or invoke from the Compose ``migrate`` service.
Reads ``DATABASE_URL`` from the environment and applies every
``db/migrations/*.sql`` file that the tracking table does not yet
list as applied.

Exit codes:

  0  every migration applied successfully (or no work to do); an
     applied migration edited since it ran is reported on stderr but
     does not change the exit code
  1  required env var missing, or its secret file is empty or unreadable
  2  one migration failed; the transaction was rolled back and
     re-running is safe
"""

from __future__ import annotations

import asyncio
import logging
import sys
from pathlib import Path


def _migrations_dir() -> Path:
    """Walk up from scripts/ to the repo root, then to db/migrations.

    The Docker image copies these into /app/db/migrations; the layout
    lookup is the same in both worlds.
    """
    here = Path(__file__).resolve()
    return here.parent.parent / "db" / "migrations"


def _baseline_path() -> Path:
    """The full schema a fresh database starts from (db/schema.sql)."""
    return Path(__file__).resolve().parent.parent / "db" / "schema.sql"


async def _run() -> int:
    from db.migrate import apply_migrations
    from runtime.secret_files import SecretFileError, database_url

    try:
        db_url = database_url()
    except SecretFileError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    if not db_url:
        print("error: DATABASE_URL not set", file=sys.stderr)
        return 1

    migrations_dir = _migrations_dir()
    try:
        result = await apply_migrations(db_url, migrations_dir, baseline=_baseline_path())
    except Exception as e:
        print(f"error: migration failed: {e}", file=sys.stderr)
        return 2

    if result.applied:
        print(f"applied {len(result.applied)} migration(s):")
        for name in result.applied:
            print(f"  + {name}")
    else:
        print("schema already up-to-date")
    if result.skipped:
        print(f"({len(result.skipped)} migration(s) already tracked)")
    # Loud but not fatal: the api waits on this service completing.
    for name in result.checksum_mismatches:
        print(
            f"ERROR: applied migration {name} was edited after it was applied "
            "(checksum mismatch); restore it and add a new migration instead",
            file=sys.stderr,
        )
    if result.usage_reports_on:
        print(
            "WARNING: the usage reports TimescaleDB sends to its maker are still on in: "
            f"{', '.join(result.usage_reports_on)}. This database user may not turn them off; "
            "as the owner of each database run: "
            "ALTER DATABASE <name> SET timescaledb.telemetry_level = 'off';",
            file=sys.stderr,
        )
    return 0


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    sys.exit(asyncio.run(_run()))


if __name__ == "__main__":  # pragma: no cover
    main()
