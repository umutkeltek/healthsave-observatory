"""Ports for tests that nobody else can take in between."""

from __future__ import annotations

import socket

# A port that refuses connections. The system never hands it out, so no other
# program can answer there.
CLOSED_PORT = 1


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
