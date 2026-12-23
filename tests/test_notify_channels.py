"""Where a message goes: the forms, what is refused, and what a failure may say.

Every send here is a real one, through Apprise, to a receiver on this machine.
"""

from __future__ import annotations

import io
import logging
import re
import socket
from pathlib import Path
from urllib.parse import quote

import pytest
from notify import channels
from notify.channels import (
    KINDS,
    SERVICES,
    BadDestination,
    check_address,
    destination,
    send,
)
from notify.message import Message

from tests.message_receivers import http_receiver, self_signed, smtp_receiver

NOTE = Message(
    title="Your week", lines=("Your record is complete.", "Nothing left your usual range.")
)
BOT = "123456789:AAHsecretsecretsecretsecretsecret00"
HA_TOKEN = "eyJhbGciOi.secretsecretsecretsecret.part-three_9"
HOOK = "https://discord.com/api/webhooks/112233445566/hook-Secret_secret0123"


def test_the_forms_build_the_address_the_service_needs() -> None:
    made = {
        "ntfy": ({"topic": "my-own-week"}, "ntfys://ntfy.sh/my-own-week", "••••week"),
        "telegram": ({"token": BOT, "chat": "-100123"}, f"tgram://{BOT}/-100123", "••••et00"),
        "home_assistant": (
            {
                "server": "http://10.0.0.5:8123/",
                "token": HA_TOKEN,
                "service": "notify.mobile_app_phone",
            },
            f"hassio://10.0.0.5:8123/?accesstoken={HA_TOKEN}&to=notify.mobile_app_phone",
            "••••ee_9",
        ),
        "discord": (
            {"webhook": HOOK},
            "discord://112233445566/hook-Secret_secret0123",
            "••••0123",
        ),
        "other": (
            {"address": "gotifys://push.example.org/AbCdEfGh123"},
            "gotifys://push.example.org/AbCdEfGh123",
            "gotifys ••••h123",
        ),
    }
    for kind, (form, address, tail) in made.items():
        built = destination(kind, form)
        assert (built.address, built.tail) == (address, tail), kind
    assert {*made, "email"} == set(KINDS)


def test_an_address_never_shows_itself_when_printed() -> None:
    built = destination("telegram", {"token": BOT, "chat": "42"})
    assert BOT not in repr(built)
    assert "secret" not in repr(built)


def test_a_short_secret_is_masked_whole() -> None:
    assert destination("ntfy", {"topic": "me"}).tail == "••••"


@pytest.mark.parametrize(
    ("kind", "form"),
    [
        ("ntfy", {}),
        ("ntfy", {"topic": "two words"}),
        ("ntfy", {"topic": "a/b"}),
        ("ntfy", {"topic": "ok", "server": "ftp://example.org"}),
        ("ntfy", {"topic": "ok", "server": "https://user:pw@example.org"}),
        ("ntfy", {"topic": "ok", "server": "https://example.org/path"}),
        ("ntfy", {"topic": "ok", "server": "https://example.org:99999"}),
        ("ntfy", {"topic": "ok\nX: y"}),
        ("telegram", {"token": "abc", "chat": "42"}),
        ("telegram", {"token": BOT, "chat": "42/../43"}),
        ("email", {"server": "mail.example.org", "to": "nobody"}),
        ("email", {"server": "mail.example.org", "to": "a@example.org,b@example.org"}),
        ("email", {"server": "mail.example.org", "to": "a@example.org", "port": "0"}),
        ("email", {"server": "mail.example.org", "to": "a@example.org", "user": "a"}),
        ("email", {"server": "mail.example.org/x", "to": "a@example.org"}),
        (
            "email",
            {
                "server": "mail.example.org",
                "to": "a@example.org",
                "user": "a",
                "password": "typed-password",
                "security": "none",
            },
        ),
        (
            "email",
            {
                "server": "mail.example.org",
                "to": "a@example.org",
                "user": "a",
                "password": "wörtlich",
            },
        ),
        ("home_assistant", {"server": "http://10.0.0.5:8123", "token": "short"}),
        ("home_assistant", {"server": "10.0.0.5:8123", "token": HA_TOKEN}),
        ("home_assistant", {"server": "http://10.0.0.5", "token": HA_TOKEN, "service": "x&y=z"}),
        ("discord", {"webhook": "https://example.org/api/webhooks/1/abc"}),
        ("discord", {"webhook": f"{HOOK}?wait=true"}),
        ("pigeon", {}),
    ],
)
def test_a_form_that_cannot_work_is_refused_without_repeating_it(kind, form) -> None:
    with pytest.raises(BadDestination) as refusal:
        destination(kind, form)
    said = str(refusal.value)
    assert said.endswith(".")
    assert not any(len(value) > 5 and value in said for value in form.values())


@pytest.mark.parametrize(
    "address",
    [
        "macosx://",
        "windows://x",
        "dbus://x",
        "gnome://x",
        "syslog://x",
        "file:///etc/passwd",
        "exec://rm",
        "python://x",
        "http://example.org",
        "https://example.org",
        "no address",
        "json:/example.org",
        "json://example.org/?attach=/etc/passwd",
        "json://example.org/?redirect=yes",
        "json://example.org/?REDIRECT=yes",
        "json://example.org/?re%64irect=yes",
        "tgram://1:a/2?template=/etc/passwd",
        "slack://a/b/c?blocks=/x",
        "discord://1/a?avatar_url=http://10.0.0.1/",
        "mailtos://a:b@example.org?pgpkey=/x",
        "ntfys://ntfy.sh/a?icon=http://x",
        "ntfys://ntfy.sh/a?store=yes",
        "json://example.org/?a=1?redirect=yes",
        "json://example.org/#x",
        "json://example.org/a;b",
        "json://example.org/a b",
        "json://example.org/" + "a" * 2000,
    ],
)
def test_an_address_that_does_more_than_send_is_refused(address: str) -> None:
    with pytest.raises(BadDestination):
        destination("other", {"address": address})


def test_every_allowed_service_is_one_apprise_can_send_to() -> None:
    from apprise import Apprise
    from notify.channels import SERVICES

    known = {
        scheme
        for service in Apprise().details()["schemas"]
        for scheme in (*(service["protocols"] or ()), *(service["secure_protocols"] or ()))
    }
    assert known >= SERVICES


def test_ntfy_gets_the_note_and_only_the_note() -> None:
    with http_receiver() as ntfy:
        built = destination("ntfy", {"server": ntfy.address, "topic": "my-week"})
        assert send("ntfy", built.address, NOTE).delivered
    [request] = ntfy.received
    assert request.json["topic"] == "my-week"
    assert request.json["title"] == "Your week"
    assert request.json["message"] == "Your record is complete.\nNothing left your usual range."
    assert "http" not in request.body.decode()
    assert not {name.lower() for name in request.headers} & {"authorization", "x-icon", "icon"}


def test_an_ntfy_token_goes_in_the_header() -> None:
    with http_receiver() as ntfy:
        built = destination(
            "ntfy", {"server": ntfy.address, "topic": "week", "token": "tk_secretsecret"}
        )
        assert send("ntfy", built.address, NOTE).delivered
    assert ntfy.received[0].headers["Authorization"] == "Bearer tk_secretsecret"


def test_home_assistant_gets_the_note_at_the_action_named() -> None:
    with http_receiver() as home:
        built = destination(
            "home_assistant",
            {"server": home.address, "token": HA_TOKEN, "service": "notify.mobile_app_phone"},
        )
        assert send("home_assistant", built.address, NOTE).delivered
    [request] = home.received
    assert request.path == "/api/services/notify/mobile_app_phone"
    assert request.headers["Authorization"] == f"Bearer {HA_TOKEN}"
    assert request.json["message"] == NOTE.body


def test_a_json_receiver_gets_the_note() -> None:
    with http_receiver() as server:
        address = f"json://127.0.0.1:{server.port}/hook?+X-Key=abc"
        assert send("other", destination("other", {"address": address}).address, NOTE).delivered
    [request] = server.received
    assert request.path == "/hook"
    assert request.json["title"] == "Your week"
    assert request.json["message"] == NOTE.body


def test_an_email_without_a_login_arrives() -> None:
    with smtp_receiver() as mail:
        built = destination(
            "email",
            {
                "server": "127.0.0.1",
                "port": str(mail.port),
                "security": "none",
                "from": "server@example.org",
                "to": "me@example.net",
            },
        )
        assert send("email", built.address, NOTE).delivered
    sender, recipients, headers, text = mail.letter()
    assert (sender, recipients) == ("server@example.org", ["me@example.net"])
    assert headers["Subject"] == "Your week"
    assert headers["From"] == "HealthSave Observatory <server@example.org>"
    assert "Your record is complete." in text
    assert "http" not in mail.letters[0][2].decode()
    assert built.tail == "••••@example.net"


def test_a_password_with_any_sign_in_it_reaches_the_mail_server_unchanged() -> None:
    password = "p@ss:w/o?r&d#;%25 +=\\"
    form = {
        "server": "127.0.0.1",
        "user": "me@example.org",
        "password": password,
        "to": "me@example.org",
    }
    address = destination("email", form).address
    with smtp_receiver(offers_login=True) as mail:
        plain = address.replace("mailtos://", "mailto://").replace("mode=starttls", "mode=insecure")
        assert send("email", plain.replace(":587", f":{mail.port}"), NOTE).delivered
    assert mail.logins == [("me@example.org", password)]


def _closed_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def test_a_dead_server_is_named_in_plain_words() -> None:
    built = destination("ntfy", {"server": f"http://127.0.0.1:{_closed_port()}", "topic": "week"})
    sent = send("ntfy", built.address, NOTE)
    assert (sent.delivered, sent.answer) == (False, "The server refused the connection.")


def test_a_dead_mail_server_is_named_in_plain_words() -> None:
    form = {"server": "127.0.0.1", "port": str(_closed_port()), "to": "me@example.org"}
    sent = send("email", destination("email", form).address, NOTE)
    assert (sent.delivered, sent.answer) == (False, "The server refused the connection.")


def test_an_unknown_name_is_named_in_plain_words() -> None:
    built = destination("ntfy", {"server": "http://nowhere.invalid", "topic": "week"})
    assert send("ntfy", built.address, NOTE).answer == "The server's name was not found."


def test_the_services_own_sentence_is_passed_on() -> None:
    with http_receiver(status=403, answer=b'{"code":40301,"error":"forbidden"}') as ntfy:
        built = destination("ntfy", {"server": ntfy.address, "topic": "my-week"})
        assert send("ntfy", built.address, NOTE).answer == "403 Forbidden: forbidden"
    with http_receiver(status=502, answer=b"<html>bad</html>") as ntfy:
        built = destination("ntfy", {"server": ntfy.address, "topic": "my-week"})
        assert send("ntfy", built.address, NOTE).answer == "502 Bad Gateway."


def test_a_certificate_nobody_signed_stops_the_letter(tmp_path) -> None:
    with smtp_receiver(certificate=self_signed(tmp_path)) as mail:
        form = {
            "server": "localhost",
            "port": str(mail.port),
            "security": "ssl",
            "user": "me",
            "password": "secret-password",
            "to": "me@example.org",
        }
        sent = send("email", destination("email", form).address, NOTE)
    assert sent.answer == "The server's certificate could not be checked."
    assert mail.logins == []


def _mail_to(port: int, to: str = "me@example.org") -> str:
    form = {"server": "127.0.0.1", "port": str(port), "security": "none", "to": to}
    return destination("email", form).address


def test_a_message_taken_without_an_answer_in_time_may_have_arrived(monkeypatch) -> None:
    monkeypatch.setattr(channels, "ANSWER_SECONDS", 0.2)
    monkeypatch.setattr(channels, "CONNECT_SECONDS", 0.2)
    with http_receiver(waits=0.6) as slow, smtp_receiver(waits=0.6) as mail:
        ntfy = destination("ntfy", {"server": slow.address, "topic": "week"}).address
        sent = [
            send("ntfy", ntfy, NOTE),
            send("other", f"json://127.0.0.1:{slow.port}/x", NOTE),
            send("email", _mail_to(mail.port), NOTE),
        ]
    assert (len(slow.received), len(mail.letters)) == (2, 1)
    assert [(one.delivered, one.may_have_arrived) for one in sent] == [(False, True)] * 3
    assert sent[0].answer == "No answer in time. The message may have arrived."
    assert all(one.answer.endswith(" The message may have arrived.") for one in sent)


def test_a_message_only_some_places_took_may_have_arrived() -> None:
    with http_receiver(refuses="gone") as ntfy:
        host = f"127.0.0.1:{ntfy.port}"
        some = send("other", f"ntfy://{host}/week/gone", NOTE)
        none = send("other", f"ntfy://{host}/gone", NOTE)
    assert len(ntfy.received) == 3
    assert (some.delivered, some.may_have_arrived) == (False, True)
    assert (none.delivered, none.may_have_arrived) == (False, False)
    with smtp_receiver(refuses="gone@example.org") as mail:
        some = send("other", f"{_mail_to(mail.port)}&cc=gone@example.org", NOTE)
        none = send("email", _mail_to(mail.port, "gone@example.org"), NOTE)
    assert len(mail.letters) == 1
    assert (some.delivered, some.may_have_arrived) == (False, True)
    assert (none.delivered, none.may_have_arrived) == (False, False)


def test_a_message_nobody_took_can_be_sent_again(tmp_path) -> None:
    closed = _closed_port()
    sent = [
        send("ntfy", f"ntfy://127.0.0.1:{closed}/week", NOTE),
        send("ntfy", "ntfy://nowhere.invalid/week", NOTE),
        send("other", f"json://127.0.0.1:{closed}/read-timeout", NOTE),
        send("email", _mail_to(closed), NOTE),
    ]
    for status in (307, 403, 429, 500, 502, 503):
        with http_receiver(status=status) as ntfy:
            sent.append(send("ntfy", f"ntfy://127.0.0.1:{ntfy.port}/week", NOTE))
    assert [(one.delivered, one.may_have_arrived) for one in sent] == [(False, False)] * 10
    with http_receiver(status=504) as gateway:
        assert send("ntfy", f"ntfy://127.0.0.1:{gateway.port}/week", NOTE).may_have_arrived


@pytest.mark.parametrize(
    ("line", "arrived"),
    [
        ("Connection to 10.0.0.9 timed out. (connect timeout=10)", False),
        ("HTTPSConnectionPool(host='x', port=443): Read timed out. (read timeout=20)", True),
        ("('Connection aborted.', ConnectionResetError(104, 'Connection reset by peer'))", True),
        ("('Connection aborted.', RemoteDisconnected('Remote end closed connection'))", True),
        ("SSLError(SSLCertVerificationError(1, 'certificate verify failed'))", False),
        ("something new", True),
    ],
)
def test_only_a_certain_no_is_a_no(line: str, arrived: bool) -> None:
    assert channels._may_have_arrived([f"Socket Exception: {line}"]) is arrived


def test_a_redirect_is_not_followed() -> None:
    with http_receiver() as elsewhere:
        with http_receiver(status=307, location=f"{elsewhere.address}/x") as ntfy:
            built = destination("ntfy", {"server": ntfy.address, "topic": "my-week"})
            sent = send("ntfy", built.address, NOTE)
        assert not sent.delivered
        assert sent.answer.startswith("307 Temporary Redirect.")
        assert elsewhere.received == []


@pytest.fixture
def every_log() -> io.StringIO:
    """All that any logger in this process would write, at the loudest level."""
    written = io.StringIO()
    handler = logging.StreamHandler(written)
    root = logging.getLogger()
    before = root.level
    root.addHandler(handler)
    root.setLevel(logging.DEBUG)
    yield written
    root.removeHandler(handler)
    root.setLevel(before)


@pytest.mark.parametrize("status", [200, 401, 500])
def test_no_part_of_an_address_is_in_a_log_or_an_answer(status, every_log, capfd) -> None:
    secrets = ["tk_secretsecret", "topicSecret", HA_TOKEN, "pathSecret", "headerSecret"]
    with http_receiver(status=status, echo=True) as server:
        host = f"127.0.0.1:{server.port}"
        addresses = [
            destination(
                "ntfy", {"server": server.address, "topic": "topicSecret", "token": secrets[0]}
            ).address,
            destination("home_assistant", {"server": server.address, "token": HA_TOKEN}).address,
            f"json://userSecret:wordSecret@{host}/pathSecret?+X-Key=headerSecret",
            f"gotify://{host}/pathSecret",
        ]
        answers = [send("other", address, NOTE).answer or "" for address in addresses]
    assert len(server.received) == len(addresses)
    everything = "\n".join([*answers, every_log.getvalue(), *capfd.readouterr()])
    for secret in [*secrets, "userSecret", "wordSecret", NOTE.lines[0]]:
        assert secret not in everything
        assert quote(secret, safe="") not in everything
    if status != 200:
        assert all(answer.startswith(str(status)) for answer in answers)


def test_a_mail_server_that_repeats_the_password_does_not_leak_it(every_log, capfd) -> None:
    with smtp_receiver(offers_login=True, refuse_login=True) as mail:
        address = (
            f"mailto://userSecret:wordSecret@example.org:{mail.port}"
            "?smtp=127.0.0.1&from=a%40example.org&to=b%40example.org&mode=insecure"
        )
        sent = send("email", address, NOTE)
    assert not sent.delivered
    assert sent.answer.startswith("535 5.7.8 Username and password not accepted")
    everything = "\n".join([sent.answer, every_log.getvalue(), *capfd.readouterr()])
    assert "userSecret" not in everything
    assert "wordSecret" not in everything


def test_a_bot_token_in_a_path_never_reaches_the_library_log(every_log) -> None:
    import urllib3
    from notify.channels import _silence_logs

    _silence_logs()
    with http_receiver() as server:
        urllib3.PoolManager().request("POST", f"{server.address}/bot{BOT}/sendMessage")
    assert BOT not in every_log.getvalue()


def test_what_the_form_accepts_the_sender_understands() -> None:
    from apprise import Apprise
    from notify.channels import _with_limits

    forms = [
        ("ntfy", {"topic": "week"}),
        ("telegram", {"token": BOT, "chat": "@mychannel"}),
        ("telegram", {"token": BOT, "chat": "-100123456"}),
        ("discord", {"webhook": HOOK}),
        ("home_assistant", {"server": "https://ha.example.org", "token": HA_TOKEN}),
        ("email", {"server": "mail.example.org", "to": "me@example.org", "security": "ssl"}),
    ]
    for kind, form in forms:
        address = destination(kind, form).address
        check_address(address)
        service = Apprise.instantiate(_with_limits(address))
        assert service is not None, kind
        assert service.redirects is False, kind


def test_every_example_address_in_the_guide_can_be_used() -> None:
    from apprise import Apprise

    filled = {
        "<token>": "AbCdEfGh1234567",
        "<user key>": "u" * 30,
        "<app token>": "a" * 30,
        "<token A>": "T1JJ3T3L2",
        "<token B>": "A1BRTD4JD",
        "<token C>": "TIiajkdnlazkcOXrIdevi7FQ",
        "<user>": "me",
        "<password>": "secret",
        "<room>": "AbCdEfGhIjKlMnOpQr",
        "<from number>": "+4915112345678",
        "<to number>": "+4915187654321",
        "<path>": "note",
    }
    guide = (Path(__file__).parents[1] / "docs" / "messages.md").read_text()
    section = guide.split("### Another address")[1].split("\n## ")[0]
    examples = re.findall(r"^\|[^|]+\| `([^`]+)` \|$", section, re.M)
    assert len(examples) == 6
    for example in examples:
        address = re.sub(r"<[^>]+>", lambda place: filled[place[0]], example)
        assert destination("other", {"address": address}).address == address
        assert Apprise.instantiate(address) is not None, example

    named = {
        *re.findall(r"`([a-z]+)`", section.split("Also accepted:")[1].split(", and the form")[0])
    }
    assert named and named <= SERVICES
