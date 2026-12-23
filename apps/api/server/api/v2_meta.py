"""GET ``/api/v2/meta`` — the v2 version surface.

Phase 0 of the datahub v2 (device-agnostic canonical hub) build. The
dashboard, plugins, and the replay orchestrator all need to read the
distinct version axes that the architecture deliberately keeps separate
(Decision H in ``docs/plans/2026-05-30-architecture-decision-record.md``):

  * ``observatory``  — the release a person installed.
  * ``api_contract`` — the iOS-locked v1 wire contract; never moves.
  * ``ontology``     — the metric registry version (Phase 1+).
  * ``normalizer``   — source→canonical parsing logic version.
  * ``fusion_policy``— multi-source best-value selection semantics.

Tying ontology to API version is explicitly rejected: ``/api/v2`` can stay
stable while the ontology rolls forward. This route is additive and lives
under the established ``/api/v2/`` namespace alongside ``v2_agents`` and
``sync`` — it does not touch any v1 surface.
"""

from __future__ import annotations

from contracts.ontology import ONTOLOGY_VERSION as _CANONICAL_ONTOLOGY_VERSION
from fastapi import APIRouter, Request
from normalization import NORMALIZER_VERSION as _CANONICAL_NORMALIZER_VERSION

# Version axes stay independent from the frozen v1 API contract. Ontology and
# normalizer versions come from their canonical packages so this discovery
# surface cannot advertise stale semantics.
API_CONTRACT_VERSION = "v1"
V2_STATUS = "in-development"
ONTOLOGY_VERSION = _CANONICAL_ONTOLOGY_VERSION
# PRODUCT-002: the canonical Apple→Observation normalizer DOES run on every
# ``POST /api/apple/batch`` (it writes canonical_observations). Drive this axis
# from the normalization package so the meta surface can't drift from the code
# and claim "no normalizer yet" while one is live.
NORMALIZER_VERSION = _CANONICAL_NORMALIZER_VERSION
FUSION_POLICY_VERSION = "0"  # no fusion layer yet (Phase 5 introduces it)

router = APIRouter(prefix="/api/v2")


@router.get("/meta")
async def v2_meta(request: Request) -> dict:
    """Return the v2 version axes. Unauthenticated, read-only, no health data."""
    return {
        "v2_status": V2_STATUS,
        "versions": {
            "observatory": request.app.version,
            "api_contract": API_CONTRACT_VERSION,
            "ontology": ONTOLOGY_VERSION,
            "normalizer": NORMALIZER_VERSION,
            "fusion_policy": FUSION_POLICY_VERSION,
        },
        "decision_record": "docs/plans/2026-05-30-architecture-decision-record.md",
    }
