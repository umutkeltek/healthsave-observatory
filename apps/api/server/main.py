"""FastAPI app construction.

This is the ONLY file in the package that calls ``FastAPI()``. Routers are
imported from ``server.api.*`` and mounted via ``include_router``.

Analysis lifespan wiring (post-Phase 4 split):
  * Load ``config.yaml`` (defaults when missing) into ``AnalysisConfig``.
  * Construct ``HealthLLMClient`` + ``AnalysisEngine`` for the inline
    ``/api/insights/trigger`` route.
  * Stash both on ``app.state`` so routes can reach them.
  * The ``AnalysisScheduler`` runs in ``apps/worker`` — NOT here.
    API uptime is no longer coupled to scheduler bugs/memory.

Phase 5G defense-in-depth: ``_assert_lifespan_state`` runs once after
the app.state attributes are populated and raises ``RuntimeError`` if
any required attribute is missing. This catches a future regression in
``lifespan()`` (e.g. someone removes the ``a.state.session_factory =
async_session`` line) at boot time — instead of silently falling
through to insights.py's degraded-mode counter at first request. The
counter is the runtime warning; this assertion is the build-time safety
net.
"""

import asyncio
import contextlib
import json
import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path

from analysis.config import load_config
from analysis.engine import AnalysisEngine
from analysis.llm.client import HealthLLMClient
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from storage.timescale.history import nobody_waits
from storage.timescale.older_phone_uploads import open_list, settle_older_uploads
from storage.timescale.phone_uploads import note_everybodys_uploads

from .api import (
    coverage,
    health_routes,
    ingest,
    insights,
    metrics,
    status,
    sync,
    v2_agents,
    v2_apple_batch,
    v2_changes,
    v2_experiments,
    v2_export,
    v2_genetics,
    v2_habit_tests,
    v2_health_auto_export,
    v2_identity,
    v2_insights,
    v2_intelligence,
    v2_lab_imports,
    v2_labs,
    v2_messages,
    v2_meta,
    v2_metrics,
    v2_moments,
    v2_owners,
    v2_privacy,
    v2_readiness,
    v2_receipts,
    v2_settings,
    v2_sources,
    v2_year,
)
from .api.deps import warn_if_auth_disabled
from .api.swr import v2_read_cache
from .db.session import async_session, engine
from .ingestion.registry import resolve_from_env

log = logging.getLogger("healthsave")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")

_REQUIRED_STATE_ATTRS: tuple[str, ...] = (
    "analysis_config",
    "analysis_engine",
    "session_factory",
    "storage",
    "audit_log",
    "measurement_projection",
    "apple_health_plugin",
)


def _assert_lifespan_state(a: FastAPI) -> None:
    """Fail loudly at startup if a required app.state attribute is missing.

    Phase 5G fix for audit MAJOR M6: pre-5G a regression in lifespan()
    that forgot to set ``session_factory`` would only surface at first
    request, where insights._record_trigger_run silently degraded to
    'just await coro' with no log line. The audit caught the silent
    path. This assertion catches the cause at boot.
    """
    missing = [name for name in _REQUIRED_STATE_ATTRS if not hasattr(a.state, name)]
    if missing:
        raise RuntimeError(
            f"FastAPI lifespan did not populate required app.state attributes: "
            f"{missing}. This is a regression in apps/api/server/main.py::lifespan."
        )


async def _warm_v2_read_cache() -> None:
    """Boot-time warmup for the process-level v2 SWR cache (``server.api.swr``).

    The canonical-coverage and source-attribution aggregates are correct but
    heavy (5-20s over the live 2M-row store). Without this, that cost lands on
    whichever request is unlucky enough to be first after boot (or after every
    TTL, before the SWR background-refresh fix). Paying it once here means the
    live "cold path" is now genuinely rare. Best-effort: a warmup failure just
    means the first real request pays the cold scan instead, same as before
    this existed — never worth failing startup over. An upload that arrives
    meanwhile goes first: see ``storage.timescale.history``.
    """
    nobody_waits.set(True)
    try:
        await asyncio.gather(
            v2_read_cache.get("canonical_coverage", v2_readiness._load_canonical_coverage),
            v2_read_cache.get("canonical_sources", v2_readiness._load_canonical_sources),
        )
    except Exception:
        log.warning(
            "v2 read-cache warmup failed; the first real request will pay the cold scan",
            exc_info=True,
        )


async def _open_older_phone_uploads() -> None:
    try:
        await asyncio.wait_for(open_list(async_session), timeout=10)
    except Exception:
        log.warning("the older uploads from Android are not looked at yet", exc_info=True)


async def _settle_older_phone_uploads() -> None:
    """Best effort, like the warmup: what it does not reach waits for the next start."""
    try:
        if (await settle_older_uploads(async_session)).uploads:
            v2_read_cache.clear()
    except Exception:
        log.warning("the older uploads from Android are not settled yet", exc_info=True)
    try:
        await note_everybodys_uploads(async_session)
    except Exception:
        log.warning("deletions from Android have to wait", exc_info=True)


@asynccontextmanager
async def lifespan(a: FastAPI):
    log.info("HealthSave server starting")
    warn_if_auth_disabled()
    config_path = Path(os.getenv("ANALYSIS_CONFIG", "/app/config.yaml"))
    analysis_config = load_config(config_path)
    llm_client = HealthLLMClient(analysis_config.llm)
    analysis_engine = AnalysisEngine(async_session, llm_client, analysis_config)
    a.state.analysis_config = analysis_config
    a.state.analysis_engine = analysis_engine
    # Phase 4D: trigger handler writes pipeline_runs records via this
    # factory. A missing attribute is a Phase 5G regression — caught
    # by _assert_lifespan_state below; insights.py also bumps a
    # PIPELINE_RUNS_LEDGER_FAILURES{phase=session_factory_missing}
    # counter at request time as a runtime safety net.
    a.state.session_factory = async_session
    storage, audit_log = resolve_from_env()
    a.state.storage = storage
    a.state.audit_log = audit_log
    if type(storage).__name__ == "PostgresIngestStorage":
        from storage.timescale.measurements import default_projection_repository

        a.state.measurement_projection = default_projection_repository
    else:
        a.state.measurement_projection = None
    log.info("storage backend resolved: %s", type(storage).__name__)
    # Phase 6.1: prime the Apple Health plugin at startup so a broken
    # plugins/ layout fails LOUD at boot rather than degrading the
    # first user request to a 500. The route's _resolve_apple_health_plugin
    # reads off app.state first; an explicit attribute beats falling
    # through to the lazy module-level cache, and the assertion below
    # catches any future regression that drops this line.
    a.state.apple_health_plugin = ingest._load_apple_health_plugin()
    log.info(
        "Apple Health plugin primed at lifespan: %s",
        type(a.state.apple_health_plugin).__name__,
    )
    _assert_lifespan_state(a)
    # Fire-and-forget: schedule, don't await, so a slow/cold canonical-store
    # scan never delays the process reporting ready. Kept as a local so
    # shutdown can cancel it cleanly instead of leaving it dangling.
    background = [asyncio.create_task(_warm_v2_read_cache())]
    if a.state.measurement_projection is not None:
        await _open_older_phone_uploads()
        background.append(asyncio.create_task(_settle_older_phone_uploads()))
    try:
        yield
    finally:
        for task in background:
            task.cancel()
        for task in background:
            with contextlib.suppress(asyncio.CancelledError):
                await task
        await engine.dispose()


# A script that sends JSON without naming a content type kept working until 1.9.5;
# newer FastAPI versions refuse it unless told otherwise.
app = FastAPI(
    title="HealthSave Observatory",
    version="1.9.7",
    lifespan=lifespan,
    strict_content_type=False,
)


@app.exception_handler(json.JSONDecodeError)
async def handle_invalid_json(_: Request, exc: json.JSONDecodeError) -> JSONResponse:
    return JSONResponse(status_code=400, content={"detail": "invalid JSON body"})


# SECURITY-004: reject oversized request bodies. This is a coarse in-app guard
# (Content-Length based); the durable limit belongs at the reverse proxy /
# gateway (e.g. nginx client_max_body_size). Keep both.
MAX_REQUEST_BODY_BYTES = int(os.getenv("MAX_REQUEST_BODY_BYTES", str(16 * 1024 * 1024)))


@app.middleware("http")
async def limit_request_body_size(request: Request, call_next):
    # The bounded genotype reader supports larger files than the frozen ingest
    # endpoints. Keep the exception exact; every other endpoint keeps its cap.
    limit = MAX_REQUEST_BODY_BYTES
    if request.method == "POST" and request.scope["path"] == "/api/v2/genetics":
        limit = 50 * 1024 * 1024
    content_length = request.headers.get("content-length")
    if content_length is not None:
        try:
            declared = int(content_length)
        except ValueError:
            return JSONResponse(status_code=400, content={"detail": "invalid Content-Length"})
        if declared > limit:
            return JSONResponse(status_code=413, content={"detail": "request body too large"})
    return await call_next(request)


app.include_router(health_routes.router)
app.include_router(ingest.router)
app.include_router(metrics.router)
app.include_router(status.router)
app.include_router(coverage.router)
app.include_router(sync.router)
app.include_router(insights.router)
app.include_router(v2_agents.router)
app.include_router(v2_apple_batch.router)
app.include_router(v2_changes.router)
app.include_router(v2_experiments.router)
app.include_router(v2_export.router)
app.include_router(v2_habit_tests.router)
app.include_router(v2_identity.router)
app.include_router(v2_insights.router)
app.include_router(v2_intelligence.router)
app.include_router(v2_labs.router)
app.include_router(v2_lab_imports.router)
app.include_router(v2_genetics.router)
app.include_router(v2_health_auto_export.router)
app.include_router(v2_messages.router)
app.include_router(v2_meta.router)
app.include_router(v2_metrics.router)
app.include_router(v2_moments.router)
app.include_router(v2_owners.router)
app.include_router(v2_privacy.router)
app.include_router(v2_readiness.router)
app.include_router(v2_receipts.router)
app.include_router(v2_settings.router)
app.include_router(v2_sources.router)
app.include_router(v2_year.router)
