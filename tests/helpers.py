"""Builders and doubles shared by the tests."""

import socket
from datetime import UTC, datetime


def fixed_clock():
    """A clock that ticks one second per read, from a fixed start."""
    state = {"n": 0}

    def clock() -> datetime:
        state["n"] += 1
        return datetime(2026, 1, 1, 0, 0, state["n"], tzinfo=UTC)

    return clock


def free_port() -> int:
    """A TCP port nobody is listening on right now."""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])
