"""The UserPromptSubmit hook that injects recall, and the follow-up report of `ea find`.

The hook does not match anything itself: it is a fresh process per message, and a cold
recall costs over a second of imports, so it could never meet the 200 ms budget. It asks
the daemon, which is warm, over `/agent/recall` with a hard client timeout, and injects
nothing on a timeout, an error or no match. It never blocks the prompt.
"""

import json
import os
import sys
import time

import httpx
import typer

from ea.agent_cli import base_url, hook_app
from ea.home import EaHome

WHOAMI_TIMEOUT = 1.0  # seconds: asked once per message, a local round trip
FOLLOW_UP_TIMEOUT = 1.0  # seconds: `ea find` is not held up by the log


def _call(
    method: str, path: str, body: dict[str, str] | None, timeout: float
) -> dict[str, object] | None:
    """The daemon's answer to this session's call, or None for any failure."""
    token = os.environ.get("EA_TOKEN")
    if not token:
        return None
    try:
        response = httpx.request(
            method,
            f"{base_url().rstrip('/')}{path}",
            headers={"Authorization": f"Bearer {token}"},
            json=body,
            timeout=timeout,
        )
        return dict(response.json()) if response.is_success else None
    except (httpx.HTTPError, ValueError, typer.Exit):
        return None


def _post(path: str, body: dict[str, str], timeout: float) -> dict[str, object] | None:
    return _call("POST", path, body, timeout)


def _timeout_seconds() -> float | None:
    """This session's agent's `timeout_ms` as seconds; None if the daemon will not say.

    The hook asks `/agent/whoami` for the agent (fast, warm daemon) so the budget is
    the agent's own setting, not the install-level one.
    """
    who = _call("GET", "/agent/whoami", None, WHOAMI_TIMEOUT)
    if who is None:
        return None
    agent = str(who["agent"])
    return EaHome.from_env().memory_settings(agent).recall.timeout_ms / 1000


@hook_app.command("recall")
def hook_recall() -> None:
    """UserPromptSubmit hook: inject the Store's cards for this message, within budget.

    Reads the hook's JSON from stdin (`prompt` is the message). The budget is the
    settings' `timeout_ms`; an answer that arrives later is dropped.
    """
    try:
        prompt = str(json.loads(sys.stdin.read()).get("prompt") or "").strip()
    except (ValueError, AttributeError):
        return
    if not prompt:
        return
    started = time.perf_counter()
    timeout = _timeout_seconds()
    if timeout is None:
        return
    answer = _post("/agent/recall", {"message": prompt}, timeout)
    if answer is None or time.perf_counter() - started > timeout:
        return
    context = str(answer.get("context") or "")
    if not context:
        return
    typer.echo(
        json.dumps(
            {
                "hookSpecificOutput": {
                    "hookEventName": "UserPromptSubmit",
                    "additionalContext": context,
                }
            }
        )
    )


def report_find(query: str) -> None:
    """Tell the daemon this session ran `ea find`: it links it to the turn's recall.

    Best effort: outside a session, or if the daemon does not answer, nothing happens.
    """
    _post("/agent/recall/followup", {"query": query}, FOLLOW_UP_TIMEOUT)
