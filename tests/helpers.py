"""Builders and doubles shared by the tests."""

import json
import os
import socket
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path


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


def sse_events(lines):
    """Yield `(event, id, data)` from the lines of an SSE response."""
    event, event_id, data = "message", None, []
    for line in lines:
        if line == "":
            if data:
                yield event, event_id, json.loads("\n".join(data))
            event, event_id, data = "message", None, []
        elif line.startswith("event:"):
            event = line[6:].strip()
        elif line.startswith("id:"):
            event_id = line[3:].strip()
        elif line.startswith("data:"):
            data.append(line[5:].strip())


def run_ea(request, *args):
    """Run the real `ea` binary as the session `request` describes, with its token."""
    ea = Path(sys.executable).parent / "ea"
    env = {**os.environ, **request.env}
    return subprocess.run([str(ea), *args], env=env, check=True, capture_output=True)
