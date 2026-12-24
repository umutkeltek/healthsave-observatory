"""What the messages routes refuse, and that a refusal never repeats a secret."""

from __future__ import annotations

import pytest
import server
import server.api.v2_messages as route
from fastapi.routing import iter_route_contexts
from fastapi.testclient import TestClient
from pydantic import ValidationError
from server.api.access import route_class
from server.api.deps import get_session
from server.api.v2_messages import MessageChoices

SECRET = "tk_verysecrettoken99"
PATH = "/api/v2/messages"


class _NoDatabase:
    async def execute(self, *_args, **_kwargs):
        raise AssertionError("a refused request must not reach the database")


@pytest.fixture
def client():
    async def session():
        yield _NoDatabase()

    server.app.dependency_overrides[get_session] = session
    try:
        with TestClient(server.app) as test_client:
            yield test_client
    finally:
        server.app.dependency_overrides.clear()


@pytest.mark.parametrize(
    "body",
    [
        {"destination": {"kind": "ntfy", "fields": {"topic": "t", "token": [SECRET]}}},
        {"destination": {"kind": "ntfy", "fields": SECRET}},
        {"destination": SECRET},
        {"destination": {"kind": "ntfy", "fields": {"topic": f"not a topic {SECRET}"}}},
        {"destination": {"kind": SECRET, "fields": {}}},
        {"destination": {"kind": "other", "fields": {"address": f"exec://{SECRET}"}}},
        {"destination": {"kind": "other", "fields": {"address": f"json://[{SECRET}/"}}},
        {"destination": {"kind": "discord", "fields": {"webhook": f"https://[{SECRET}"}}},
        {"destination": {"kind": "ntfy", "fields": {"topic": SECRET * 200}}},
        {"dashboard_url": f"http://me:{SECRET}@home.lan"},
        {"dashboard_url": f"http://[{SECRET}"},
        {"note_hour": SECRET},
    ],
)
def test_a_refused_request_is_not_repeated(client, body) -> None:
    answer = client.put(PATH, json=body)
    assert answer.status_code == 422
    assert SECRET not in answer.text
    assert answer.json()["detail"]


def test_without_a_key_nothing_is_saved_and_the_answer_says_what_to_do(client, monkeypatch) -> None:
    monkeypatch.setattr(route, "_can_store", lambda: False)
    answer = client.put(
        PATH, json={"destination": {"kind": "ntfy", "fields": {"topic": "observatory-9f2c"}}}
    )
    assert answer.status_code == 409
    assert "HDH_TOKEN_ENC_KEY" in answer.json()["detail"]


@pytest.mark.parametrize(
    "address", ["home.lan:3000", "javascript:alert(1)", "http://", "http://home lan", "ftp://home"]
)
def test_the_dashboard_address_is_a_web_address(address: str) -> None:
    with pytest.raises(ValidationError):
        MessageChoices(dashboard_url=address)


def test_an_empty_dashboard_address_is_none() -> None:
    assert MessageChoices(dashboard_url="  ").dashboard_url is None
    assert MessageChoices(dashboard_url="http://10.0.0.5:3000").dashboard_url


def test_only_the_owner_key_reaches_the_messages() -> None:
    routes = [
        (method, each.path)
        for each in iter_route_contexts(server.app.routes)
        if (each.path or "").startswith(PATH)
        for method in each.methods
    ]
    assert len(routes) == 5
    assert {route_class(method, path) for method, path in routes} == {"admin"}
