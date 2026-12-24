from __future__ import annotations

from types import SimpleNamespace

import pytest
import server
import server.api.v2_settings as route
from contracts._base import DEFAULT_OWNER_ID
from fastapi.testclient import TestClient
from pydantic import ValidationError
from server.api.deps import get_session
from server.api.swr import SwrCache
from server.api.v2_settings import (
    UpdateAnalyticalTimeRequest,
    get_analytical_time,
    update_analytical_time,
)


class _Session:
    def __init__(self):
        self.committed = False

    async def commit(self):
        self.committed = True


class _Repo:
    def __init__(self, current=None):
        self.current = current
        self.update_args = None

    async def get(self, session):
        return self.current

    async def update(self, session, **kwargs):
        self.update_args = kwargs
        self.current = SimpleNamespace(**kwargs, revision=4)
        return self.current

    async def create(self, session, **kwargs):
        if self.current is not None:
            return None
        self.current = SimpleNamespace(**kwargs, revision=1)
        return self.current


@pytest.fixture(autouse=True)
def counted_again(monkeypatch) -> list:
    """Whose days were counted again, and whether that was before the commit."""
    calls: list = []

    async def _time_zone_changed(session, *, owner_id):
        calls.append((owner_id, session.committed))

    monkeypatch.setattr(route, "time_zone_changed", _time_zone_changed)
    return calls


async def test_get_returns_safe_defaults_before_first_save(monkeypatch) -> None:
    monkeypatch.setattr(route, "default_repository", _Repo())
    view = await get_analytical_time(_Session())
    assert view.time_zone == "UTC"
    assert view.day_boundary_minutes == 240
    assert view.day_boundary == "04:00"
    assert view.sleep_day_assignment == "wake_time"
    assert view.revision == 0


async def test_update_validates_persists_and_commits(monkeypatch, counted_again) -> None:
    repo = _Repo()
    monkeypatch.setattr(route, "default_repository", repo)
    session = _Session()
    view = await update_analytical_time(
        UpdateAnalyticalTimeRequest(time_zone="Europe/Istanbul", day_boundary_minutes=270),
        session,
    )
    assert repo.update_args == {"time_zone": "Europe/Istanbul", "day_boundary_minutes": 270}
    assert session.committed is True
    assert counted_again == [(DEFAULT_OWNER_ID, False)]
    assert view.day_boundary == "04:30"
    assert view.revision == 4


def test_update_rejects_unknown_timezone_and_late_boundary() -> None:
    with pytest.raises(ValidationError, match="known IANA"):
        UpdateAnalyticalTimeRequest(time_zone="Mars/Olympus", day_boundary_minutes=240)
    with pytest.raises(ValidationError):
        UpdateAnalyticalTimeRequest(time_zone="UTC", day_boundary_minutes=721)


@pytest.fixture
def client(monkeypatch):
    async def session():
        yield _Session()

    monkeypatch.setattr(route, "default_repository", _Repo())
    server.app.dependency_overrides[get_session] = session
    try:
        with TestClient(server.app) as test_client:
            yield test_client
    finally:
        server.app.dependency_overrides.clear()


def _save(client, zone: str, **headers):
    return client.put(
        "/api/v2/settings/analytical-time",
        json={"time_zone": zone, "day_boundary_minutes": 0},
        headers=headers,
    )


FIRST_ONLY = {"If-None-Match": "*"}


def test_the_first_visit_saves_the_browsers_zone_once(client) -> None:
    assert _save(client, "Europe/Istanbul", **FIRST_ONLY).status_code == 200

    from_a_trip = _save(client, "America/Los_Angeles", **FIRST_ONLY)

    assert from_a_trip.status_code == 412
    assert client.get("/api/v2/settings/analytical-time").json()["time_zone"] == "Europe/Istanbul"


def test_utc_saved_on_purpose_stays_utc(client) -> None:
    assert _save(client, "UTC").status_code == 200

    assert _save(client, "Asia/Kolkata", **FIRST_ONLY).status_code == 412
    assert client.get("/api/v2/settings/analytical-time").json()["time_zone"] == "UTC"


def test_settings_can_still_be_changed_by_hand(client) -> None:
    _save(client, "Europe/Istanbul", **FIRST_ONLY)

    assert _save(client, "America/Los_Angeles").json()["time_zone"] == "America/Los_Angeles"


async def test_counts_kept_from_before_are_read_again_after_a_change() -> None:
    kept = SwrCache()
    days = iter([62, 61])

    async def days_covered() -> int:
        return next(days)

    async def shown() -> int:
        return await kept.get("canonical_coverage", days_covered, ttl_seconds=60)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(route, "default_repository", _Repo())
        patch.setattr(route, "v2_read_cache", kept, raising=False)
        assert [await shown(), await shown()] == [62, 62]
        await update_analytical_time(
            UpdateAnalyticalTimeRequest(time_zone="Asia/Tokyo", day_boundary_minutes=0), _Session()
        )
        assert await shown() == 61
