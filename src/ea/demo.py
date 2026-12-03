"""The script behind `--launcher fake` when the daemon runs for a browser test or a demo.

It echoes like `echo_script`, and acts like a session for two prompts: a message that
starts `ask approval` files an approval request with `ea ask approval`, and one that
starts `ask choice` files a choice. A worker session (a task on the ledger) finishes
its task with `ea task done`, so approving carries on all the way.
"""

import re
import subprocess
import sys
from collections.abc import Sequence

from ea.launcher import Hang, LauncherEvent, StartRequest, TextDelta, echo_script

PAYLOAD = "Hello, can we move our meeting to Friday?"
WORKER = re.compile(r"ea task done (\w+)")


def _ea(request: StartRequest, *args: str) -> None:
    command = [sys.executable, "-c", "from ea.cli import app; app()", *args]
    subprocess.run(command, env={**request.env}, check=True, capture_output=True)


def demo_script(request: StartRequest) -> Sequence[LauncherEvent | Hang]:
    """Echo the prompt, or file an ask, or finish the worker task, by the prompt."""
    prompt = request.prompt
    if prompt.startswith("ask approval"):
        _ea(
            request,
            "ask",
            "approval",
            "Email Dr. Okafor to move the meeting",
            "--kind",
            "mail.send",
            "--target",
            "Dr. Okafor's office",
            "--payload",
            PAYLOAD,
            "--as",
            "you",
            "--why",
            "Tuesday clashes with the board call",
        )
        return [TextDelta("I asked for your OK.")]
    if prompt.startswith("ask choice"):
        _ea(
            request,
            "ask",
            "choice",
            "Which flight?",
            "--option",
            "Morning | 07:10, direct",
            "--option",
            "Evening | 19:40, one stop",
            "--recommend",
            "1",
            "--something-else",
        )
        return [TextDelta("I asked which flight.")]
    worker = WORKER.search(prompt)
    if worker is not None:
        _ea(request, "task", "done", worker.group(1), "--gist", "Carried on")
        return [TextDelta("done")]
    return echo_script(request)
