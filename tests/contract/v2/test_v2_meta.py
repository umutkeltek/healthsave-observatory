"""``/api/v2/meta`` version surface — Phase 0 v2 contract.

The route must exist, stay additive (no v1 impact), and expose the four
distinct version axes the architecture keeps separate (Decision H:
api_contract / ontology / normalizer / fusion_policy), beside the release a
person installed (``observatory``).
"""

from __future__ import annotations

import pytest
from fastapi.routing import iter_route_contexts
from server.api.v2_meta import v2_meta
from server.main import app
from starlette.requests import Request


async def _meta() -> dict:
    return await v2_meta(Request({"type": "http", "app": app}))


def test_meta_route_is_mounted() -> None:

    paths = {getattr(route, "path", None) for route in iter_route_contexts(app.routes)}
    assert "/api/v2/meta" in paths


@pytest.mark.asyncio
async def test_meta_exposes_separate_version_axes() -> None:
    body = await _meta()
    versions = body["versions"]
    assert set(versions) == {
        "observatory",
        "api_contract",
        "ontology",
        "normalizer",
        "fusion_policy",
    }
    # The iOS-locked contract axis must read v1 and must never be coupled to
    # the ontology axis (Decision H explicitly rejects that coupling).
    assert versions["api_contract"] == "v1"


@pytest.mark.asyncio
async def test_meta_names_the_installed_release() -> None:
    from scripts.release_notes import pyproject_version

    assert (await _meta())["versions"]["observatory"] == pyproject_version()


@pytest.mark.asyncio
async def test_meta_normalizer_version_reflects_the_live_normalizer() -> None:
    from normalization import NORMALIZER_VERSION

    body = await _meta()
    # PRODUCT-002: the canonical normalizer runs on every batch, so this axis
    # must reflect the real version, not "0"/"no normalizer yet".
    assert NORMALIZER_VERSION == "0.4.0"
    assert body["versions"]["normalizer"] == NORMALIZER_VERSION
    assert body["versions"]["normalizer"] != "0"


@pytest.mark.asyncio
async def test_meta_ontology_version_reflects_the_live_registry() -> None:
    from contracts.ontology import ONTOLOGY_VERSION

    body = await _meta()
    assert body["versions"]["ontology"] == ONTOLOGY_VERSION
