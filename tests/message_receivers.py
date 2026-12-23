"""Local stand-ins for the services a message goes to. Nothing leaves the machine."""

from __future__ import annotations

import base64
import json
import socketserver
import ssl
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from email import message_from_bytes, policy
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID


@dataclass
class Received:
    path: str
    headers: dict[str, str]
    body: bytes

    @property
    def json(self) -> dict:
        return json.loads(self.body)


@dataclass
class HttpReceiver:
    port: int = 0
    status: int = 200
    answer: bytes = b"{}"
    location: str | None = None
    echo: bool = False
    waits: float = 0
    refuses: str | None = None
    received: list[Received] = field(default_factory=list)

    @property
    def address(self) -> str:
        return f"http://127.0.0.1:{self.port}"


@contextmanager
def http_receiver(status: int = 200, answer: bytes = b"{}", **kwargs) -> Iterator[HttpReceiver]:
    state = HttpReceiver(status=status, answer=answer, **kwargs)

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            body = self.rfile.read(int(self.headers.get("content-length") or 0))
            state.received.append(Received(self.path, dict(self.headers.items()), body))
            time.sleep(state.waits)
            answer = state.answer
            if state.echo:
                heard = f"{self.path} {self.headers.get('authorization')} {body.decode()}"
                answer = json.dumps({"error": heard}).encode()
            refused = state.refuses is not None and state.refuses.encode() in body
            self.send_response(403 if refused else state.status)
            if state.location:
                self.send_header("location", state.location)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(answer)))
            self.end_headers()
            self.wfile.write(answer)

        do_GET = do_PUT = do_POST

        def log_message(self, *args: object) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", state.port), Handler)
    state.port = server.server_address[1]
    yield from _served(server, state)


@dataclass
class SmtpReceiver:
    port: int = 0
    refuse_login: bool = False
    waits: float = 0
    refuses: str | None = None
    logins: list[tuple[str, str]] = field(default_factory=list)
    letters: list[tuple[str, list[str], bytes]] = field(default_factory=list)

    def letter(self) -> tuple[str, list[str], dict[str, str], str]:
        sender, recipients, raw = self.letters[-1]
        parsed = message_from_bytes(raw, policy=policy.default)
        text = parsed.get_body(("plain", "html")).get_content()
        return sender, recipients, dict(parsed.items()), text


@contextmanager
def smtp_receiver(
    *,
    offers_login: bool = False,
    refuse_login: bool = False,
    certificate: Path | None = None,
    waits: float = 0,
    refuses: str | None = None,
):
    """``waits`` seconds before it says that it took a letter; ``refuses`` one recipient."""
    state = SmtpReceiver(refuse_login=refuse_login, waits=waits, refuses=refuses)

    class Handler(socketserver.StreamRequestHandler):
        def say(self, line: str) -> None:
            self.wfile.write(f"{line}\r\n".encode())

        def handle(self) -> None:
            sender, recipients = "", []
            self.say("220 receiver ready")
            while line := self.rfile.readline():
                command = line.decode().strip()
                verb = command[:4].upper()
                if verb == "EHLO":
                    self.say("250-receiver")
                    self.say("250 AUTH PLAIN" if offers_login else "250 8BITMIME")
                elif verb == "AUTH":
                    _, user, password = base64.b64decode(command.split()[2]).decode().split("\0")
                    state.logins.append((user, password))
                    self.say(
                        f"535 5.7.8 Username and password not accepted for {user} {password}"
                        if state.refuse_login
                        else "235 ok"
                    )
                elif verb == "MAIL":
                    sender = command.partition("<")[2].partition(">")[0]
                    self.say("250 ok")
                elif verb == "RCPT":
                    recipient = command.partition("<")[2].partition(">")[0]
                    if recipient == state.refuses:
                        self.say("550 no such person")
                        continue
                    recipients.append(recipient)
                    self.say("250 ok")
                elif verb == "DATA":
                    self.say("354 go on")
                    raw = b""
                    while (part := self.rfile.readline()) not in (b".\r\n", b""):
                        raw += part[1:] if part.startswith(b"..") else part
                    state.letters.append((sender, recipients, raw))
                    time.sleep(state.waits)
                    self.say("250 ok")
                elif verb == "QUIT":
                    self.say("221 bye")
                    return
                else:
                    self.say("250 ok")

    class Server(socketserver.ThreadingTCPServer):
        allow_reuse_address = True
        daemon_threads = True

        def get_request(self):
            connection, address = super().get_request()
            if certificate is not None:
                context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
                context.load_cert_chain(certificate)
                connection = context.wrap_socket(connection, server_side=True)
            return connection, address

    server = Server(("127.0.0.1", 0), Handler)
    state.port = server.server_address[1]
    yield from _served(server, state)


def _served(server, state):
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02})
    thread.start()
    try:
        yield state
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def self_signed(folder: Path) -> Path:
    """A certificate for ``localhost`` that no authority has signed."""
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "localhost")])
    now = datetime.now(UTC)
    certificate = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(days=1))
        .not_valid_after(now + timedelta(days=1))
        .add_extension(x509.SubjectAlternativeName([x509.DNSName("localhost")]), critical=False)
        .sign(key, hashes.SHA256())
    )
    path = folder / "receiver.pem"
    path.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
        + certificate.public_bytes(serialization.Encoding.PEM)
    )
    return path
