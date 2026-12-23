"""The Messages card's requests, from an empty server to a message that arrived."""

from __future__ import annotations

import json
import os
from datetime import UTC, datetime, timedelta
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest
from httpx import ASGITransport, AsyncClient

from tests.message_receivers import http_receiver

pytestmark = [
    pytest.mark.e2e,
    pytest.mark.skipif(
        not os.getenv("E2E_DATABASE_URL"),
        reason="set E2E_DATABASE_URL to run the messages proof (see `make e2e`)",
    ),
]

PATH = "/api/v2/messages"
TOPIC = "observatory-9f2c"
TOKEN = "tk_verysecrettoken99"
CHOICES = {
    "weekly_note": True,
    "feed_reminder": True,
    "habit_line": True,
    "include_numbers": False,
    "note_weekday": 6,
    "note_hour": 18,
    "dashboard_url": None,
}


@pytest.fixture
async def client(sessions, monkeypatch):
    import server
    import server.api.v2_messages as route
    from server.api.deps import get_session

    async def session():
        async with sessions() as each:
            yield each

    monkeypatch.setattr(route, "DEFAULT_OWNER_ID", sessions.owner)
    server.app.dependency_overrides[get_session] = session
    transport = ASGITransport(app=server.app)
    async with AsyncClient(transport=transport, base_url="http://test", timeout=60) as each:
        yield each
    server.app.dependency_overrides.clear()


def _ntfy(server: str) -> dict:
    return {"kind": "ntfy", "fields": {"server": server, "topic": TOPIC, "token": TOKEN}}


async def test_before_setup_nothing_is_on_and_the_preview_is_there(client) -> None:
    view = (await client.get(PATH)).json()
    assert ZoneInfo(view.pop("time_zone"))
    assert view == {
        "can_store_destination": True,
        "destination": None,
        "settings": CHOICES,
        "next_note_at": None,
        "last_delivered": None,
        "problem": None,
    }
    note = (await client.get(f"{PATH}/preview")).json()
    assert note["title"]
    assert 1 <= len(note["lines"]) <= 12
    assert (await client.post(f"{PATH}/test")).status_code == 409


async def test_a_server_without_a_key_says_so(client, monkeypatch) -> None:
    from auth import keyring

    monkeypatch.delenv("HDH_TOKEN_ENC_KEY")
    keyring._keyring_from_env.cache_clear()
    assert (await client.get(PATH)).json()["can_store_destination"] is False
    refused = await client.put(PATH, json={"destination": _ntfy("https://ntfy.sh")})
    assert refused.status_code == 409
    assert (await client.put(PATH, json=CHOICES)).status_code == 200


async def test_saving_testing_and_forgetting_a_destination(client) -> None:
    with http_receiver() as phone:
        saved = await client.put(PATH, json=CHOICES | {"destination": _ntfy(phone.address)})
        view = saved.json()
        assert view["destination"] == {"kind": "ntfy", "hint": "••••9f2c", "readable": True}
        assert view["next_note_at"] is not None

        test = await client.post(f"{PATH}/test")
        assert test.json() == {"delivered": True, "answer": None}
        assert "This is where your messages will arrive." in phone.received[0].body.decode()
        assert phone.received[0].headers["Authorization"] == f"Bearer {TOKEN}"

        again = await client.post(f"{PATH}/test")
        assert (again.status_code, again.headers["retry-after"]) == (429, "10")
        assert len(phone.received) == 1

    view = (await client.get(PATH)).json()
    assert view["last_delivered"]["kind"] == "test"

    kept = await client.put(PATH, json=CHOICES | {"habit_line": False})
    assert kept.json()["destination"]["kind"] == "ntfy"
    assert kept.json()["settings"]["habit_line"] is False

    gone = await client.delete(f"{PATH}/destination")
    assert (gone.json()["destination"], gone.json()["next_note_at"]) == (None, None)
    assert gone.json()["settings"]["habit_line"] is False
    for answer in (saved, test, again, kept, gone):
        assert TOPIC not in answer.text
        assert TOKEN not in answer.text


async def test_the_answer_of_a_service_that_repeats_the_token_hides_it(client) -> None:
    with http_receiver(status=403, echo=True) as phone:
        await client.put(PATH, json=CHOICES | {"destination": _ntfy(phone.address)})
        test = (await client.post(f"{PATH}/test")).json()
    assert test["delivered"] is False
    assert test["answer"].startswith("403")
    assert TOKEN not in json.dumps(test)
    assert TOPIC not in json.dumps(test)


async def test_a_note_that_could_not_be_sent_is_told_until_a_test_arrives(client, sessions) -> None:
    from storage.defaults import message_repository

    with http_receiver() as phone:
        await client.put(PATH, json=CHOICES | {"destination": _ntfy(phone.address)})
        now = datetime.now(UTC) + timedelta(seconds=1)
        async with sessions() as session:
            row = await message_repository().claim(
                session,
                kind="weekly",
                key=f"weekly:{uuid4()}",
                due_at=now,
                now=now,
                owner_id=sessions.owner,
            )
            await message_repository().failed(
                session,
                log_id=row.id,
                error="The server refused the connection.",
                next_attempt_at=None,
            )
            await session.commit()
        problem = (await client.get(PATH)).json()["problem"]
        assert problem == {
            "kind": "weekly",
            "due_on": now.date().isoformat(),
            "answer": "The server refused the connection.",
            "next_try_at": None,
        }
        async with sessions() as session:
            await message_repository().test_delivered(
                session, now=now + timedelta(minutes=1), owner_id=sessions.owner
            )
            await session.commit()
    assert (await client.get(PATH)).json()["problem"] is None


async def test_a_destination_no_key_opens_is_shown_as_unreadable(client, monkeypatch) -> None:
    from auth import generate_key, keyring

    await client.put(PATH, json=CHOICES | {"destination": _ntfy("https://ntfy.sh")})
    monkeypatch.setenv("HDH_TOKEN_ENC_KEY", generate_key())
    keyring._keyring_from_env.cache_clear()
    assert (await client.get(PATH)).json()["destination"]["readable"] is False
    test = (await client.post(f"{PATH}/test")).json()
    assert test == {
        "delivered": False,
        "answer": "This server's key cannot open the saved destination. "
        "Set it up again in Settings.",
    }


async def test_the_preview_shows_numbers_only_when_asked(client, sessions) -> None:
    await client.put(PATH, json=CHOICES | {"dashboard_url": "http://10.0.0.5:3000"})
    without = (await client.get(f"{PATH}/preview")).json()
    asked = (await client.get(f"{PATH}/preview", params={"include_numbers": True})).json()
    assert without["lines"][-1].endswith("http://10.0.0.5:3000")
    assert asked["lines"][-1].endswith("http://10.0.0.5:3000")
