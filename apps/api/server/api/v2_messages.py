"""Settings, preview and test of the messages this server sends to its person.

The destination goes in and never comes out: every answer carries its kind and
a masked tail, and a request that is refused is not repeated in the refusal.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal
from urllib.parse import urlsplit

from auth import DEFAULT_OWNER_ID, TokenEncryptionError, active_key_version
from contracts._base import V2Model
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from notify import service
from notify.channels import BadDestination, destination
from pydantic import Field, field_validator
from sqlalchemy.ext.asyncio import AsyncSession
from storage.timescale.messages import (
    MessageSettings,
    SavedDestinationUnreadable,
    default_repository,
)

from .deps import get_session, verify_api_key

NO_KEY = (
    "This server has no key to lock a password with. Set HDH_TOKEN_ENC_KEY in the .env file "
    "and restart the server."
)

Kind = Literal["weekly", "gap", "habit"]


class _RefusesQuietly(APIRoute):
    """FastAPI puts the refused value into its 422 answer; it can be a password."""

    def get_route_handler(self) -> Any:
        handle = super().get_route_handler()

        async def quietly(request: Request) -> Any:
            try:
                return await handle(request)
            except RequestValidationError as error:
                said = [
                    {key: item[key] for key in ("loc", "msg", "type")} for item in error.errors()
                ]
                raise HTTPException(status_code=422, detail=said) from None

        return quietly


router = APIRouter(
    prefix="/api/v2/messages",
    dependencies=[Depends(verify_api_key)],
    route_class=_RefusesQuietly,
)


class MessageChoices(V2Model):
    weekly_note: bool = True
    feed_reminder: bool = True
    habit_line: bool = True
    include_numbers: bool = False
    note_weekday: int = Field(default=6, ge=0, le=6, description="0 is Monday, 6 is Sunday")
    note_hour: int = Field(default=18, ge=0, le=23)
    dashboard_url: str | None = Field(default=None, max_length=200)

    @field_validator("dashboard_url")
    @classmethod
    def only_a_plain_address(cls, value: str | None) -> str | None:
        value = (value or "").strip()
        if not value:
            return None
        try:
            parts = urlsplit(value)
            usable = parts.scheme in {"http", "https"} and bool(parts.hostname)
        except ValueError:
            usable = False
        if not usable or "@" in parts.netloc or any(not c.isprintable() or c == " " for c in value):
            raise ValueError("must be a web address that starts with http:// or https://")
        return value


class DestinationForm(V2Model):
    kind: str
    fields: dict[str, str] = Field(default_factory=dict, max_length=20)


class SaveMessagesRequest(MessageChoices):
    destination: DestinationForm | None = Field(
        default=None, description="Left out: the saved destination stays."
    )


class DestinationView(V2Model):
    kind: str
    hint: str
    readable: bool = Field(description="False when no key on this server opens it any more.")


class DeliveredView(V2Model):
    kind: Literal["weekly", "gap", "habit", "test"]
    delivered_at: datetime


class ProblemView(V2Model):
    kind: Kind
    due_on: date
    answer: str
    next_try_at: datetime | None = Field(description="Null when the server has stopped trying.")


class MessagesView(V2Model):
    can_store_destination: bool
    destination: DestinationView | None
    settings: MessageChoices
    time_zone: str
    next_note_at: datetime | None
    last_delivered: DeliveredView | None
    problem: ProblemView | None


class MessagePreview(V2Model):
    title: str
    lines: list[str]


class TestResult(V2Model):
    delivered: bool
    answer: str | None


def _can_store() -> bool:
    try:
        return bool(active_key_version())
    except TokenEncryptionError:
        return False


async def _person(session: AsyncSession) -> MessageSettings:
    saved = await default_repository.get_settings(session, owner_id=DEFAULT_OWNER_ID)
    return saved or MessageSettings(owner_id=DEFAULT_OWNER_ID)


async def _view(session: AsyncSession) -> MessagesView:
    person = await _person(session)
    now = await service.status(session, person)
    where = None
    if person.destination_kind is not None:
        try:
            await default_repository.open_destination(session, owner_id=person.owner_id)
            readable = True
        except SavedDestinationUnreadable:
            readable = False
        where = DestinationView(
            kind=person.destination_kind, hint=person.destination_tail or "", readable=readable
        )
    return MessagesView(
        can_store_destination=_can_store(),
        destination=where,
        settings=MessageChoices(
            **{name: getattr(person, name) for name in MessageChoices.model_fields}
        ),
        time_zone=now.time_zone,
        next_note_at=now.next_note_at,
        last_delivered=_last_delivered(person, now),
        problem=ProblemView(
            kind=now.problem.kind,
            due_on=now.problem.due_on,
            answer=now.problem.answer,
            next_try_at=now.problem.next_try_at,
        )
        if now.problem
        else None,
    )


def _last_delivered(person: MessageSettings, now: service.Status) -> DeliveredView | None:
    row, test = now.last_delivered, person.last_test_delivered_at
    if row is not None and row.delivered_at and (test is None or row.delivered_at >= test):
        return DeliveredView(kind=row.kind, delivered_at=row.delivered_at)
    return DeliveredView(kind="test", delivered_at=test) if test else None


@router.get("", response_model=MessagesView)
async def get_messages(
    session: AsyncSession = Depends(get_session, scope="function"),
) -> MessagesView:
    return await _view(session)


@router.put("", response_model=MessagesView)
async def save_messages(
    body: SaveMessagesRequest, session: AsyncSession = Depends(get_session, scope="function")
) -> MessagesView:
    now = service.utc_now()
    if body.destination is not None:
        try:
            where = destination(body.destination.kind, body.destination.fields)
        except BadDestination as error:
            raise HTTPException(status_code=422, detail=str(error)) from None
        if not _can_store():
            raise HTTPException(status_code=409, detail=NO_KEY)
        await default_repository.save_destination(
            session,
            kind=where.kind,
            address=where.address,
            tail=where.tail,
            now=now,
            owner_id=DEFAULT_OWNER_ID,
        )
    choices = MessageSettings(
        owner_id=DEFAULT_OWNER_ID,
        **{name: getattr(body, name) for name in MessageChoices.model_fields},
    )
    await default_repository.save_settings(session, choices, now=now)
    await session.commit()
    return await _view(session)


@router.delete("/destination", response_model=MessagesView)
async def forget_destination(
    session: AsyncSession = Depends(get_session, scope="function"),
) -> MessagesView:
    await default_repository.delete_destination(
        session, now=service.utc_now(), owner_id=DEFAULT_OWNER_ID
    )
    await session.commit()
    return await _view(session)


@router.post("/test", response_model=TestResult)
async def send_a_test(session: AsyncSession = Depends(get_session, scope="function")) -> TestResult:
    """Send one test to the saved destination and pass its answer on."""
    try:
        sent = await service.send_test(session, owner_id=DEFAULT_OWNER_ID)
    except service.NoDestination:
        raise HTTPException(status_code=409, detail="Choose first where messages go.") from None
    except service.TestTooSoon:
        wait = int(service.TEST_EVERY.total_seconds())
        raise HTTPException(
            status_code=429,
            detail=f"One test in {wait} seconds. Wait a moment and send it again.",
            headers={"Retry-After": str(wait)},
        ) from None
    return TestResult(delivered=sent.delivered, answer=sent.answer)


@router.get("/preview", response_model=MessagePreview)
async def preview_note(
    include_numbers: bool | None = None,
    session: AsyncSession = Depends(get_session, scope="function"),
) -> MessagePreview:
    """The weekly note as it would go out today; nothing needs to be set up."""
    person = await _person(session)
    message = await service.preview(
        session,
        owner_id=person.owner_id,
        include_numbers=person.include_numbers if include_numbers is None else include_numbers,
        dashboard_url=person.dashboard_url,
    )
    return MessagePreview(title=message.title, lines=list(message.lines))
