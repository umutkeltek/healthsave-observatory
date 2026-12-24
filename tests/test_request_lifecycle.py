"""What a request keeps, and what it accepts, when the web framework is raised."""

from __future__ import annotations

from fastapi import BackgroundTasks, Depends, FastAPI
from fastapi.routing import APIRoute, iter_route_contexts
from fastapi.testclient import TestClient
from server.db.session import get_session
from server.main import app


def _dependants(dependant):
    for each in dependant.dependencies:
        yield each
        yield from _dependants(each)


def test_every_route_gives_its_session_back_before_the_answer() -> None:
    asked = [
        (route.path, each.scope)
        for route in iter_route_contexts(app.routes)
        if isinstance(route.original_route, APIRoute)
        for each in _dependants(route.original_route.dependant)
        if each.call is get_session
    ]
    assert len(asked) > 50
    assert [path for path, scope in asked if scope != "function"] == []


def test_function_scope_closes_before_background_work() -> None:
    events: list[str] = []

    async def session():
        events.append("open")
        yield "session"
        events.append("closed")

    small = FastAPI()

    @small.get("/")
    async def read(tasks: BackgroundTasks, _: str = Depends(session, scope="function")) -> dict:
        tasks.add_task(events.append, "background")
        return {}

    assert TestClient(small).get("/").status_code == 200
    assert events == ["open", "closed", "background"]


def test_json_without_a_content_type_is_still_read() -> None:
    assert app.router.strict_content_type is False
