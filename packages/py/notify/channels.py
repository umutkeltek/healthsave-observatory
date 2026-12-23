"""Where messages go, and the one place that sends them.

The person fills in the fields of a service they know; the address for Apprise
is built here. An address typed by hand passes a list of services and options
that only ever talk to the network: Apprise can also run programs, read files
and draw on a desktop, and none of that may be reached from a settings page.

An address holds passwords. It is never logged, and an answer is cleaned of
every part of it before anybody sees or stores it.
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from http import HTTPStatus
from typing import Any
from urllib.parse import parse_qsl, quote, unquote, urlsplit

from analysis.egress import EgressPolicy, EgressRoute, PayloadClass
from auth import last4

from .message import Message

log = logging.getLogger("notify")

LONGEST_ADDRESS = 2000
LONGEST_ANSWER = 200
CONNECT_SECONDS, ANSWER_SECONDS, WHOLE_SEND_SECONDS = 10, 20, 60
SENDER = "HealthSave Observatory"
MAY_HAVE_ARRIVED = "The message may have arrived."


def _words(text: str) -> frozenset[str]:
    return frozenset(text.split())


SERVICES = _words(
    """apprise apprises bark barks discord gchat gotify gotifys hassio hassios json jsons
    mailto mailtos matrix matrixs mmost mmosts nctalk nctalks ntfy ntfys pbul pover rocket
    rockets signal signals slack tgram threema workflows zulip"""
)
# Left out on purpose: options that read a file (template, blocks, pgp keys), fetch
# another address (attach, avatar_url, icon), follow a redirect, or change what counts
# as sent (optional, retry, store, format).
OPTIONS = _words(
    """accesstoken api-version archive auth badge batch bcc botname call category
    cc channel channels delay discovery email expire flags from group gwid hsreq id interval
    key level mdv method mode msgtype name nid pa path powerautomate prefix preview priority
    reply route routeid secret sig silent smtp sound status tags team thread to token topic
    ttl tts url_prefix user ver verify version volume webhook workspace wrap xtags"""
)

_HOST = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?|\[[0-9A-Fa-f:.]+\]")
_EMAIL = re.compile(r"[^@\s<>\"',;]+@[^@\s<>\"',;]+\.[^@\s<>\"',;.]+")
_DISCORD = re.compile(
    r"https://(?:canary\.|ptb\.)?discord(?:app)?\.com/api/(?:v\d+/)?webhooks/(\d+)/([\w-]+)/?"
)
_PORTS = {"starttls": 587, "ssl": 465, "none": 25}


class BadDestination(ValueError):
    """The form cannot be used. The text never repeats what was typed."""


@dataclass(frozen=True, slots=True)
class Destination:
    kind: str
    address: str = field(repr=False)
    tail: str


@dataclass(frozen=True, slots=True)
class Sent:
    """``may_have_arrived``: no full yes, and no certain no either. Such a message
    is never sent again."""

    delivered: bool
    answer: str | None = None
    may_have_arrived: bool = False


def _masked(secret: str) -> str:
    return last4(secret) if len(secret) >= 8 else "••••"


def _part(value: str) -> str:
    return quote(value, safe="")


def _server(address: str) -> tuple[bool, str]:
    """``https://host:port`` as (secure, ``host:port``)."""
    try:
        parts = urlsplit(address.rstrip("/"))
    except ValueError:
        raise BadDestination("The address of the server is not complete.") from None
    if parts.scheme not in {"http", "https"}:
        raise BadDestination("Start the address with http:// or https://.")
    if parts.path or parts.query or parts.fragment or "@" in parts.netloc:
        raise BadDestination("Type only the server's address, without a path or a password.")
    try:
        port = parts.port
    except ValueError:
        raise BadDestination("The port must be a number from 1 to 65535.") from None
    host = parts.netloc.rpartition(":")[0] if port is not None else parts.netloc
    if not _HOST.fullmatch(host):
        raise BadDestination("The address of the server is not complete.")
    return parts.scheme == "https", host if port is None else f"{host}:{port}"


def _ntfy(form: Mapping[str, str]) -> tuple[str, str]:
    topic, token = form.get("topic", ""), form.get("token", "")
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", topic):
        raise BadDestination("A topic has only letters, digits, - and _, 64 at most.")
    secure, host = _server(form.get("server") or "https://ntfy.sh")
    login, options = (f"{_part(token)}@", "?auth=token") if token else ("", "")
    return f"{'ntfys' if secure else 'ntfy'}://{login}{host}/{topic}{options}", _masked(topic)


def _telegram(form: Mapping[str, str]) -> tuple[str, str]:
    token, chat = form.get("token", ""), form.get("chat", "")
    if not re.fullmatch(r"\d+:[A-Za-z0-9_-]{20,}", token):
        raise BadDestination("A bot token is a number, a colon and a long word, from @BotFather.")
    if not re.fullmatch(r"-?\d+|@?[A-Za-z]\w{3,}", chat):
        raise BadDestination("The chat is a number, or a channel's name with @.")
    return f"tgram://{token}/{chat}", _masked(token)


def _email(form: Mapping[str, str]) -> tuple[str, str]:
    security = form.get("security") or "starttls"
    if security not in _PORTS:
        raise BadDestination("Choose STARTTLS, TLS or no encryption.")
    server, recipient = form.get("server", ""), form.get("to", "")
    sender = form.get("from") or recipient
    if not _HOST.fullmatch(server):
        raise BadDestination("The address of the server is not complete.")
    if not (_EMAIL.fullmatch(recipient) and _EMAIL.fullmatch(sender)):
        raise BadDestination("Type a whole e-mail address, like name@example.org.")
    port = form.get("port") or str(_PORTS[security])
    if not (port.isascii() and port.isdigit() and 0 < int(port) < 65536):
        raise BadDestination("The port must be a number from 1 to 65535.")
    user, password = form.get("user", ""), form.get("password", "")
    if bool(user) != bool(password):
        raise BadDestination("Type both the user name and the password, or neither.")
    if not password.isascii() or not user.isascii():
        raise BadDestination("The user name and password can only have plain letters and signs.")
    if user and security == "none":
        raise BadDestination("A password is only sent over an encrypted connection.")
    login = f"{_part(user)}:{_part(password)}@" if user else ""
    domain = sender.rpartition("@")[2]
    options = {"smtp": server, "from": f"{SENDER} <{sender}>", "to": recipient}
    if security != "none":
        options["mode"] = security
    query = "&".join(f"{name}={_part(value)}" for name, value in options.items())
    scheme = "mailto" if security == "none" else "mailtos"
    return f"{scheme}://{login}{domain}:{port}?{query}", f"••••@{recipient.rpartition('@')[2]}"


def _home_assistant(form: Mapping[str, str]) -> tuple[str, str]:
    token, service = form.get("token", ""), form.get("service", "")
    if not re.fullmatch(r"[A-Za-z0-9._-]{20,}", token):
        raise BadDestination("Paste the whole long-lived access token from Home Assistant.")
    if service and not re.fullmatch(r"[a-z0-9_]+\.[a-z0-9_]+", service):
        raise BadDestination("The action looks like notify.mobile_app_my_phone.")
    secure, host = _server(form.get("server", ""))
    target = f"&to={service}" if service else ""
    return (
        f"{'hassios' if secure else 'hassio'}://{host}/?accesstoken={token}{target}",
        _masked(token),
    )


def _discord(form: Mapping[str, str]) -> tuple[str, str]:
    webhook = _DISCORD.fullmatch(form.get("webhook", ""))
    if webhook is None:
        raise BadDestination("Paste the whole webhook URL that Discord shows.")
    return f"discord://{webhook[1]}/{webhook[2]}", _masked(webhook[2])


def _other(form: Mapping[str, str]) -> tuple[str, str]:
    address = form.get("address", "")
    check_address(address)
    return address, f"{address.partition(':')[0].lower()} {_masked(address)}"


_FORMS: dict[str, Callable[[Mapping[str, str]], tuple[str, str]]] = {
    "ntfy": _ntfy,
    "telegram": _telegram,
    "email": _email,
    "home_assistant": _home_assistant,
    "discord": _discord,
    "other": _other,
}
KINDS = tuple(_FORMS)


def destination(kind: str, form: Mapping[str, str]) -> Destination:
    """The address the fields of one service make. Raises BadDestination."""
    fields = {name: value.strip() for name, value in form.items()}
    if any(not character.isprintable() for value in fields.values() for character in value):
        raise BadDestination("Remove the line breaks and other hidden characters.")
    if any(len(value) > LONGEST_ADDRESS for value in fields.values()):
        raise BadDestination("One of the fields is too long.")
    if kind not in _FORMS:
        raise BadDestination("Choose where the messages go.")
    address, tail = _FORMS[kind](fields)
    check_address(address)
    return Destination(kind=kind, address=address, tail=tail)


def check_address(address: str) -> None:
    """Refuse an address that could do anything but send over the network."""
    if len(address) > LONGEST_ADDRESS:
        raise BadDestination("This address is too long.")
    scheme, separator, rest = address.partition("://")
    if not separator or not rest:
        raise BadDestination("An address starts with the name of its service, like ntfys://.")
    if scheme.lower() not in SERVICES:
        raise BadDestination("Messages cannot go to this kind of address.")
    try:
        urlsplit(address)
    except ValueError:
        raise BadDestination("This address is not complete.") from None
    # One reading only: what is checked here must be what Apprise reads.
    if rest.count("?") > 1 or any(mark in rest for mark in (" ", "#", "\\", ";")):
        raise BadDestination("Write ?, #, ;, \\ and spaces inside a value as %3F, %23, and so on.")
    for name, _ in parse_qsl(rest.partition("?")[2], keep_blank_values=True):
        if name[:1] not in {"+", "-", ":", " "} and name.lower() not in OPTIONS:
            raise BadDestination("This address has an option that is not allowed here.")


def send(kind: str, address: str, message: Message) -> Sent:
    """Send one message. Blocks for a minute at most; never raises for a service.

    Saving a destination is the person's own opt-in, so the egress rule is asked
    with it. What may leave is a finding, never a raw reading.
    """
    envelope = EgressPolicy(allow_cloud=True).enforce(
        route=EgressRoute(provider=kind), payload_class=PayloadClass.FINDINGS
    )
    log.info("a message leaves: service=%s class=%s", kind, envelope.payload_class.value)
    check_address(address)
    _silence_logs()
    from apprise import Apprise, AppriseAsset, NotifyFormat

    asset = AppriseAsset(
        app_id=SENDER,
        app_desc=SENDER,
        app_url="",
        image_url_mask="",
        image_url_logo="",
        image_path_mask=False,
        async_mode=False,
        http_redirects=False,
        storage_mode="memory",
        allow_templates=False,
        secure_logging=True,
        pgp_autogen=False,
        pem_autogen=False,
        service_timeout=WHOLE_SEND_SECONDS,
    )
    try:
        service = Apprise.instantiate(_with_limits(address), asset=asset)
        if service is None or not service.enabled:
            return Sent(False, "The address is not complete, or the service does not know it.")
        sender = Apprise(asset=asset)
        sender.add(service)
        result = sender.notify(
            body=message.body,
            title=message.title,
            body_format=NotifyFormat.TEXT,
            log_level=logging.DEBUG,
        )
        if result:
            return Sent(True)
        said = [str(entry.message) for entry in result.logs()]
    except Exception as error:  # noqa: BLE001 - its text can hold the address
        said = [f"{type(error).__name__}: {error}"]
    answer = _answer(said, address=address, message=message)
    if _may_have_arrived(said):
        return Sent(False, f"{answer} {MAY_HAVE_ARRIVED}", may_have_arrived=True)
    return Sent(False, answer)


def _with_limits(address: str) -> str:
    limits = f"cto={CONNECT_SECONDS}&rto={ANSWER_SECONDS}&redirect=no&emojis=no&retry=0"
    if address.lower().startswith("matrix"):
        # Its encryption needs keys kept on disk between two messages.
        limits += "&e2ee=no"
    return f"{address}{'&' if '?' in address else '?'}{limits}"


class _Nothing(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        return False


_NOTHING = _Nothing()


def _silence_logs() -> None:
    """Apprise and the HTTP library below it write addresses into their logs.
    Apprise's records reach only its own result; the library's reach nobody."""
    own = logging.getLogger("apprise")
    own.propagate = False
    own.setLevel(logging.DEBUG)
    if not any(isinstance(handler, logging.NullHandler) for handler in own.handlers):
        own.addHandler(logging.NullHandler())
    for name in ("urllib3.connectionpool", "urllib3.util.retry", "urllib3.connection"):
        logging.getLogger(name).addFilter(_NOTHING)


_REASONS = (
    (r"timed? ?out|timeout", "No answer in time."),
    (
        r"name or service not known|name resolution|nodename nor servname|getaddrinfo"
        r"|no address associated|failed to resolve",
        "The server's name was not found.",
    ),
    (r"connection refused", "The server refused the connection."),
    (r"no route to host|network is unreachable", "The server cannot be reached from here."),
    (r"certificate", "The server's certificate could not be checked."),
    (
        r"wrong.version.number|record.layer|ssl.?error|starttls",
        "The encrypted connection could not be made.",
    ),
    (
        r"connection (?:reset|aborted)|remote end closed|remotedisconnected"
        r"|connection unexpectedly closed",
        "The server closed the connection.",
    ),
)
# ntfy adds two digits of its own to the code: 40301.
_HTTP_CODE = re.compile(r"\berror ?[=:] ?([1-5]\d\d)(?:\d\d)?\b", re.I)
_CAUSE = re.compile(r"Socket Exception: (.*)")
_SMTP_CODE = re.compile(r"\(([2-5]\d\d), b?(['\"])(.*?)\2")


# What ended one try, as Apprise's services log it.
_ENDED = re.compile(r"Socket Exception: |did not finish within |\berror ?[=:] ?[1-5]\d\d", re.I)
_NOT_TAKEN = re.compile(
    r"failed to establish a new connection|connect timeout|name resolution|failed to resolve"
    r"|connection refused|no route to host|network is unreachable|certificate|handshake"
    r"|wrong.version.number",
    re.I,
)
_NO_ANSWER = re.compile(
    r"read timed out|read timeout|connection (?:aborted|reset)|remote end closed"
    r"|remotedisconnected|did not finish within ",
    re.I,
)


def _may_have_arrived(said: Iterable[str]) -> bool:
    """False only when it is certain that nobody got the message."""
    lines = [line for line in said if not line.startswith("Response Details")]
    # One of several places took it: Apprise names each one that did.
    if any(re.match(r"Sent |SMTP recipient .* was refused", line, re.S) for line in lines):
        return True
    letter = any(line.startswith("Sending email to ") for line in lines)
    if not letter and any("while submitting email" in line for line in lines):
        # The mail server was lost before it was given a letter.
        return False
    ended = [line for line in lines if _ENDED.search(line)]
    return not ended or not all(_certainly_not_taken(line) for line in ended)


def _certainly_not_taken(line: str) -> bool:
    if _SMTP_CODE.search(line):
        return True
    http = _HTTP_CODE.search(line)
    if http:
        # A gateway that waited in vain does not know what the service did.
        return int(http[1]) >= 300 and int(http[1]) != HTTPStatus.GATEWAY_TIMEOUT
    return bool(_NOT_TAKEN.search(line)) and not _NO_ANSWER.search(line)


def _answer(said: Iterable[str], *, address: str, message: Message) -> str:
    """The service's own answer in one short line, without any part of the address."""
    lines = list(said)
    everything = "\n".join(lines)
    smtp = _SMTP_CODE.search(everything)
    http = _HTTP_CODE.search(everything)
    if smtp:
        answer = f"{smtp[1]} {_unescaped(smtp[3])}"
    elif http or "Response Details" in everything:
        answer = _http_answer(int(http[1]) if http else 0, lines, message)
    else:
        for pattern, plain in _REASONS:
            if re.search(pattern, everything, re.I):
                return plain
        cause = _CAUSE.search(everything)
        answer = cause[1] if cause else ""
    answer = " ".join(_without(answer, _parts(address)).split())
    if len(answer) > LONGEST_ANSWER:
        answer = f"{answer[: LONGEST_ANSWER - 1].rstrip()}…"
    return answer or "The service did not take the message and gave no reason."


def _unescaped(text: str) -> str:
    return re.sub(r"\\[rnt]|\\x[0-9a-f]{2}", " ", text)


def _http_answer(code: int, lines: list[str], message: Message) -> str:
    try:
        plain = f"{code} {HTTPStatus(code).phrase}"
    except ValueError:
        plain = str(code) if code else "Not accepted"
    if 300 <= code < 400:
        return f"{plain}. The address leads to another address; type that one."
    detail = next((found for line in lines if (found := _detail(line))), None)
    if detail is None or any(line in detail for line in (message.title, *message.lines)):
        return f"{plain}."
    return f"{plain}: {detail}"


def _detail(line: str) -> str | None:
    """The sentence a service put in its JSON answer, if it put one there."""
    found = re.search(r"Response Details:\s*b?(['\"])(\{.*\})\1", line, re.S)
    if found is None:
        return None
    text = found[2]
    try:
        body: Any = json.loads(text.encode().decode("unicode_escape"))
    except ValueError:
        return None
    for name in ("description", "error", "message", "errorDescription"):
        value = body.get(name) if isinstance(body, dict) else None
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def _parts(address: str) -> list[str]:
    """Everything in an address that could name a person, a place or a secret."""
    parts = urlsplit(address)
    found = {parts.username, parts.password, parts.hostname, parts.netloc, parts.path, address}
    found.update(parts.path.split("/"))
    for name, value in parse_qsl(parts.query, keep_blank_values=True):
        if name not in {"auth", "mode", "verify", "method", "priority"}:
            found.update({value, *re.findall(r"[^\s<>,]+@[^\s<>,]+", value)})
    plain = {unquote(part) for part in found if part}
    whole = {part for part in plain | {quote(part, safe="") for part in plain} if part.strip("/")}
    return sorted(whole, key=len, reverse=True)


def _without(text: str, parts: Iterable[str]) -> str:
    text = re.sub(r"\b[a-z][a-z0-9+.-]*://\S+", "…", text, flags=re.I)
    for part in parts:
        pattern = re.escape(part)
        if len(part) < 4:
            pattern = rf"(?<!\w){pattern}(?!\w)"
        text = re.sub(pattern, "…", text, flags=re.I)
    return text
