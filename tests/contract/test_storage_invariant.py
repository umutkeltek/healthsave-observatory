"""SQLAlchemy-import invariant: enforce the storage boundary.

The Phase 5 storage ports framework has one architectural goal:
sqlalchemy imports are confined to ``packages/py/storage/`` — the
``ports.py`` Protocols use ``AsyncSession`` for typing; everything
in ``timescale/`` runs the actual SQL. Nothing else in
``packages/py/`` or ``apps/`` should reach for sqlalchemy directly.
This test guards that invariant — *forward-only*. Each file
currently allowed to import sqlalchemy outside the storage zone is
named explicitly; new violations fail CI.

The allowlist categorizes each entry by why it's there and what
phase will retire it. As we migrate code into storage/, we delete
entries from this list and the test catches any backsliding.

The test fails in two directions:
1. A file in the allowlist no longer exists or no longer imports
   sqlalchemy → tighten the allowlist (drop the entry).
2. A new file outside the storage zone imports sqlalchemy without
   being in the allowlist → migrate it into storage/ or add it
   here with a deferral note.

Neither case is allowed to slip silently. Both are CI failures.
"""

from __future__ import annotations

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SCAN_ROOTS = (REPO_ROOT / "packages" / "py", REPO_ROOT / "apps")
# The whole storage package is the allowed zone — `ports.py` uses
# `AsyncSession` for Protocol typing; `timescale/` runs the SQL.
STORAGE_ZONE = REPO_ROOT / "packages" / "py" / "storage"

# Matches both `import sqlalchemy` and `from sqlalchemy[.foo] import …`
# at the start of a line.
_IMPORT_RE = re.compile(r"^\s*(?:import|from)\s+sqlalchemy(?:\.|\s|$)", re.MULTILINE)


# ---- Allowlist ---------------------------------------------------
#
# Each entry is a path relative to REPO_ROOT, paired with the reason
# it exists. The reason names the phase that retires the entry, OR
# "stays" for entries that are correct long-term (engine/session
# bootstrap and AsyncSession typing in route signatures).
#
# Goal: the list shrinks toward "stays"-only. Entries flagged for
# migration are technical-debt markers with a phase number attached.
ALLOWLIST: dict[str, str] = {
    # --- Stays — long-term correct outside storage/timescale/ ---
    "apps/api/server/db/session.py": (
        "stays — engine/session bootstrap (FastAPI lifecycle, not data access)"
    ),
    "apps/worker/worker/listener.py": (
        "stays — AsyncSessionFactory typing for the APScheduler listener. "
        "Phase 5G lifted the inline _lookup_run_id SQL into "
        "storage.timescale.runs.lookup_id_by_idempotency_key; the only "
        "remaining sqlalchemy import here is the `async_sessionmaker` "
        "type hint."
    ),
    # AsyncSession typing in route handler signatures (Depends pattern).
    # These do not run raw SQL — they pass the session to repositories.
    "apps/api/server/api/ingest.py": (
        "stays — AsyncSession typing for Depends(); repository calls only"
    ),
    "apps/api/server/api/insights.py": (
        "stays — AsyncSession typing for Depends(); repository calls only"
    ),
    "apps/api/server/api/v2_metrics.py": (
        "stays — v2 read API. AsyncSession typing for Depends(); the SQL lives in "
        "storage.timescale.observations (CanonicalObservationRepository), not the route."
    ),
    "apps/api/server/api/v2_identity.py": (
        "stays — v2 Source/Device/Stream read API. AsyncSession typing for Depends(); "
        "the SQL lives in storage.timescale.registry, not the route."
    ),
    "apps/api/server/api/v2_changes.py": (
        "stays — v2 change-fingerprint read. AsyncSession typing for Depends(); "
        "composes readiness/sync/briefing repositories, no SQL in the route."
    ),
    "apps/api/server/api/v2_receipts.py": (
        "stays — v2 receipts read. AsyncSession typing for Depends(); composes "
        "intelligence/readiness/sync repositories, no SQL in the route."
    ),
    "apps/api/server/api/v2_insights.py": (
        "stays — v2 insights read/trigger API. AsyncSession typing for Depends(); the "
        "SQL lives in storage.timescale.briefings (fetch_correlations), not the route."
    ),
    "apps/api/server/api/v2_export.py": (
        "stays — v2 data-export API. AsyncSession typing for Depends(); the SQL "
        "lives in storage.timescale.export (TimescaleExportRepository), not the route."
    ),
    "apps/api/server/api/v2_experiments.py": (
        "stays — v2 experiment engine API (candidates + lifecycle). AsyncSession typing "
        "for Depends(); the SQL lives in storage.timescale.{briefings,experiments}, the "
        "stats are the pure analysis.statistical.experiment{_readiness,s}, and the "
        "read→stats→write orchestration is analysis.experiments.ExperimentRunner."
    ),
    "apps/api/server/api/v2_habit_tests.py": (
        "stays — v2 habit test API. AsyncSession typing for Depends(); the flow is "
        "analysis.habit_tests and the SQL lives in storage.timescale.habit_tests."
    ),
    "apps/api/server/api/v2_agents.py": (
        "stays — Phase 7-E route. AsyncSession typing for Depends() + "
        "sqlalchemy.exc.IntegrityError catch to map FK violations on a "
        "missing proposal_id to a 404. All actual SQL stays in "
        "storage.timescale.agents (the Phase 7-B repository)."
    ),
    "apps/api/server/api/v2_intelligence.py": (
        "stays — ADR-0003 Intelligence settings API. AsyncSession typing for Depends(); "
        "the SQL lives in storage.timescale.intelligence (TimescaleIntelligenceRepository), "
        "destination classification is analysis.egress, and the route only orchestrates "
        "those — no raw SQL here."
    ),
    "apps/api/server/api/v2_privacy.py": (
        "stays — v2 egress-posture API. AsyncSession typing for Depends(); the route "
        "passes the session to analysis.intelligence.resolve_llm_config (which reads via "
        "storage.timescale.intelligence) and runs the pure analysis.egress policy — no "
        "raw SQL here."
    ),
    "apps/api/server/api/v2_messages.py": (
        "stays — settings, preview and test of the person's own messages. AsyncSession "
        "typing for Depends(); the SQL lives in storage.timescale.messages, not the route."
    ),
    "apps/api/server/api/v2_settings.py": (
        "stays — Observatory analytical-time settings API. AsyncSession typing for "
        "Depends(); the route passes the session to the storage-backed observatory "
        "settings repository — no raw SQL in the route module."
    ),
    "apps/api/server/api/v2_apple_batch.py": (
        "stays — Apple HealthKit v2 ingest route (Plan 2026-09-03 Slice 2). "
        "AsyncSession typing for Depends(); the identity-aware deletion SQL "
        "lives in storage.timescale.measurements (mark_canonical_observations_superseded, "
        "mark_v1_dedicated_superseded — added in this slice), not the route. "
        "Canonical + projection SQL lives in storage.timescale.observations and "
        "the apple-health plugin, not the route."
    ),
    "apps/api/server/api/v2_health_auto_export.py": (
        "stays — ingest route for the app Health Auto Export. AsyncSession typing for "
        "Depends(); the SQL lives in storage.timescale.health_auto_export, not the route."
    ),
    "apps/api/server/api/v2_moments.py": (
        "stays — Personal-context moments CRUD. AsyncSession typing for Depends(); "
        "the route passes the session to the storage-backed moments repository — "
        "no raw SQL in the route module."
    ),
    "apps/api/server/api/health_routes.py": (
        "stays — readiness probe runs SELECT 1; trivial enough to skip migration"
    ),
    "apps/api/server/api/status.py": (
        "stays — Apple Health status endpoint reads count(*) per metric table. "
        "Phase 5G decided NOT to migrate the SQL into storage/timescale/measurements.py: "
        "the route's silent-fallback semantics ({count:0} on any failure) are part of "
        "the iOS wire contract — wrapping behind a repository would either change the "
        "contract or duplicate the same try/except shape behind a layer of indirection. "
        "STATUS_QUERY_FAILURES{metric, exception} counter (added 5G-3) is the "
        "operator-side surface."
    ),
    "apps/api/server/api/coverage.py": (
        "stays — lean companion to /api/apple/status: reads max(<time>) per metric "
        "table for iOS backfill-recovery reconciliation. Same rationale as status.py: "
        "the silent-fallback-to-None semantics are part of the iOS reconciliation "
        "contract (a failing metric degrades to None so the deliveryIncomplete flag "
        "stays set), so wrapping behind a repository would change the contract or "
        "duplicate the try/except shape. Reuses the STATUS_QUERY_FAILURES counter."
    ),
    # Phase 5F retired the four `packages/py/analysis/*` entries here:
    #   engine.py, statistical/aggregator.py, statistical/anomaly.py,
    #   statistical/trends.py — their SQL now lives in
    #   `packages/py/storage/timescale/analysis.py`. The originals are
    #   the analysis orchestrators; they reach the SQL via a lazy
    #   `_sql()` import. The allowlist is now "stays-only" — every
    #   remaining entry is long-term-correct outside the storage zone.
}


def _files_with_sqlalchemy_imports() -> set[str]:
    """All files under packages/py/ + apps/ that import sqlalchemy,
    relative to REPO_ROOT, excluding the storage zone."""
    out: set[str] = set()
    for root in SCAN_ROOTS:
        for path in root.rglob("*.py"):
            # Skip files inside the allowed zone.
            try:
                path.relative_to(STORAGE_ZONE)
            except ValueError:
                pass
            else:
                continue
            text = path.read_text()
            if _IMPORT_RE.search(text):
                out.add(str(path.relative_to(REPO_ROOT)))
    return out


def test_no_unexpected_sqlalchemy_imports() -> None:
    """Every file outside storage/timescale/ that imports sqlalchemy
    must be in ALLOWLIST. New violations fail this test."""
    found = _files_with_sqlalchemy_imports()
    unexpected = found - ALLOWLIST.keys()
    assert not unexpected, (
        "sqlalchemy imports outside storage/timescale/ in unallowed files:\n"
        + "\n".join(f"  - {p}" for p in sorted(unexpected))
        + "\n\nMigrate the SQL into packages/py/storage/timescale/, or — if it's "
        "long-term correct outside the storage zone — add the path to ALLOWLIST "
        "in tests/contract/test_storage_invariant.py with a 'stays — <reason>' note."
    )


def test_allowlist_has_no_stale_entries() -> None:
    """Every ALLOWLIST entry must still exist + still import sqlalchemy.

    When a phase migrates a file's SQL into storage/, the file either
    no longer exists or no longer imports sqlalchemy. In both cases the
    allowlist entry must be deleted — keeping it around hides the win
    and lets a new violation slip in under the same name.
    """
    found = _files_with_sqlalchemy_imports()
    stale = ALLOWLIST.keys() - found
    assert not stale, (
        "ALLOWLIST contains stale entries (file gone or no longer imports sqlalchemy):\n"
        + "\n".join(f"  - {p}" for p in sorted(stale))
        + "\n\nDelete the entry from tests/contract/test_storage_invariant.py."
    )


def test_storage_timescale_baseline() -> None:
    """Sanity: the timescale subpackage has at least the modules we
    expect. Not strictly an invariant — just a smoke check that the
    test isn't accidentally pointing at an empty directory and
    trivially passing. Phase 5A/B/C established four Timescale impls.
    """
    timescale = STORAGE_ZONE / "timescale"
    expected_modules = {
        "runs.py",
        "briefings.py",
        "ingest.py",
        "measurements.py",
        "analysis.py",
    }
    actual = {p.name for p in timescale.iterdir() if p.suffix == ".py"}
    missing = expected_modules - actual
    assert not missing, f"Expected timescale modules missing: {missing}"


def test_migrated_v2_routes_depend_on_ports_not_timescale_adapters() -> None:
    """Routes migrated to storage ports must not import concrete Timescale adapters.

    ``storage.defaults`` owns production adapter selection; route modules keep
    their dependency on ``storage.ports`` so tests can substitute fakes at the
    interface.
    """
    migrated = {
        "apps/api/server/api/sync.py",
        "apps/api/server/api/v2_experiments.py",
        "apps/api/server/api/v2_metrics.py",
        "apps/api/server/api/v2_insights.py",
        "apps/api/server/api/v2_agents.py",
        "apps/api/server/api/v2_readiness.py",
    }
    offenders = []
    for rel in migrated:
        text = (REPO_ROOT / rel).read_text()
        if "storage.timescale" in text:
            offenders.append(rel)

    assert not offenders, (
        "migrated v2 routes imported concrete storage.timescale adapters:\n"
        + "\n".join(f"  - {path}" for path in sorted(offenders))
        + "\n\nImport storage.ports plus storage.defaults instead; concrete Timescale "
        "selection belongs behind the storage seam."
    )


def test_ingest_route_depends_on_observation_port_not_timescale_adapter() -> None:
    """The canonical Observation write is ingest truth, so the route uses the port seam."""
    text = (REPO_ROOT / "apps/api/server/api/ingest.py").read_text()

    assert "storage.timescale.observations" not in text
