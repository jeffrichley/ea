"""A stand-in `claude` executable that plays a recorded stream-json session.

The Agent SDK launches it as it would `claude` and talks stream-json over stdin and
stdout. It answers the SDK's control requests, and on each user message plays the
cassette named by EA_CASSETTE, a JSONL file of what `claude` wrote to stdout. A line
with a `replay` key is a directive for this player, not output:

- `{"replay": "hang"}`: stop playing and wait (for an interrupt, or for the SDK to
  give up and close stdin).
- `{"replay": "on_interrupt", "emit": {...}}`: what to write when interrupted.
- `{"replay": "exit", "code": 1, "stderr": "..."}`: write stderr and exit.

EA_REPLAY_LOG, if set, is a file this appends one JSON line to per call: its argv, then
each user prompt, so a test can see what the launcher asked of `claude`.

Standard library only: it runs under whichever interpreter the test fixture names.
"""

import json
import os
import queue
import sys
import threading
from pathlib import Path
from typing import Any


def emit(obj: dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(obj) + "\n")
    sys.stdout.flush()


def log(entry: dict[str, Any]) -> None:
    path = os.environ.get("EA_REPLAY_LOG")
    if path:
        with open(path, "a") as handle:
            handle.write(json.dumps(entry) + "\n")


def respond(request_id: str) -> None:
    emit(
        {
            "type": "control_response",
            "response": {
                "subtype": "success",
                "request_id": request_id,
                "response": {},
            },
        }
    )


def main() -> int:
    log(
        {
            "argv": sys.argv[1:],
            "env": {
                k: v
                for k, v in os.environ.items()
                if k.startswith("EA_TOKEN") or k == "EA_URL"
            },
        }
    )
    cassette = [
        json.loads(line)
        for line in Path(os.environ["EA_CASSETTE"]).read_text().splitlines()
        if line.strip()
    ]
    on_interrupt = next(
        (line["emit"] for line in cassette if line.get("replay") == "on_interrupt"),
        None,
    )
    inbox: queue.Queue[dict[str, Any] | None] = queue.Queue()

    def read_stdin() -> None:
        for line in sys.stdin:
            inbox.put(json.loads(line))
        inbox.put(None)

    threading.Thread(target=read_stdin, daemon=True).start()

    while (message := inbox.get()) is not None:
        if message["type"] == "control_request":
            respond(message["request_id"])
        elif message["type"] == "user":
            log({"prompt": message["message"]["content"]})
            code = play(cassette, inbox, on_interrupt)
            if code is not None:
                return code
    return 0


def play(
    cassette: list[dict[str, Any]],
    inbox: "queue.Queue[dict[str, Any] | None]",
    on_interrupt: dict[str, Any] | None,
) -> int | None:
    """Write the cassette's lines; None to keep serving, else the exit code."""
    for line in cassette:
        directive = line.get("replay")
        if directive is None:
            emit(line)
        elif directive == "hang":
            return wait_for_interrupt(inbox, on_interrupt)
        elif directive == "exit":
            sys.stderr.write(line.get("stderr", ""))
            return int(line.get("code", 1))
    return None


def wait_for_interrupt(
    inbox: "queue.Queue[dict[str, Any] | None]", on_interrupt: dict[str, Any] | None
) -> int | None:
    while (message := inbox.get()) is not None:
        if message["type"] == "control_request":
            respond(message["request_id"])
            if message["request"]["subtype"] == "interrupt":
                if on_interrupt is not None:
                    emit(on_interrupt)
                return None
    return 0


if __name__ == "__main__":
    sys.exit(main())
