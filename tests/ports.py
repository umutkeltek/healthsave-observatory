"""Ports for tests that nobody else can take in between."""

from __future__ import annotations

import socket

_held: list[socket.socket] = []


def closed_port() -> int:
    """A port that refuses connections: bound but not listening, until the tests end."""
    if not _held:
        _held.append(socket.socket())
        _held[0].bind(("127.0.0.1", 0))
    return _held[0].getsockname()[1]


def free_port() -> int:
    """A port to listen on later.

    It lies below the range from which the system serves "any free port", so no
    outgoing connection takes it first.
    """
    for port in range(20_000, 30_000):
        with socket.socket() as probe:
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                probe.bind(("127.0.0.1", port))
            except OSError:
                continue
            return port
    raise OSError("no free port between 20000 and 29999")
