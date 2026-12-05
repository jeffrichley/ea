"""Checks: a cheap script that decides whether a routine fires, before any model wakes.

A check lives in its owner's home and runs as `ea.scripts.run_script` does for command
jobs, with a 30 s timeout, plus a read-only `ea` token. It reads its saved state as JSON
on stdin (`null` the first time) and prints `{"fire": bool, "state": any, "note": str}`.
`fire` is required; `state` replaces the saved state when given (up to 16 KB); `note` is
inlined into the worker's prompt on a fire. Anything else (bad JSON, a non-zero exit, a
timeout, state too large) is an error: nothing fires and the state is not saved.

What is kept between checks lives in the routine's `check_state` column as one envelope
(`{"state": ..., "last": {...}}`, see `Routines.record_check`), so a check needs no
migration of its own.
"""

import json
from dataclasses import dataclass
from typing import Any

from ea.outcomes import ERROR, OK
from ea.scripts import ScriptResult
from ea.store import make_gist

CHECK_TIMEOUT_SECONDS = 30.0
STATE_MAX_BYTES = 16 * 1024
ERRORS_BEFORE_CARD = 3


@dataclass(frozen=True)
class Verdict:
    """What a check decided: fire or not, the note, and the new state if it sent one."""

    fire: bool
    note: str
    has_state: bool
    state: Any = None


@dataclass(frozen=True)
class CheckError:
    """Why a check's run counts as an error: one line."""

    why: str


def read_verdict(result: ScriptResult) -> Verdict | CheckError:
    """The check's verdict, or the error its run counts as."""
    if result.outcome != OK:
        return CheckError(result.gist or result.outcome)
    try:
        data = json.loads(result.stdout)
    except ValueError:
        return CheckError("the check did not print JSON: print {fire, state, note}")
    if not isinstance(data, dict) or not isinstance(data.get("fire"), bool):
        return CheckError("the check's JSON needs a true/false `fire`")
    note = data.get("note", "")
    if not isinstance(note, str):
        return CheckError("the check's `note` must be text")
    has_state = "state" in data
    if has_state and len(json.dumps(data["state"]).encode()) > STATE_MAX_BYTES:
        return CheckError(
            f"the check's state is over {STATE_MAX_BYTES // 1024} KB: keep less"
        )
    return Verdict(data["fire"], note, has_state, data.get("state"))


def error_result(error: Exception) -> ScriptResult:
    """A check that could not run at all, as a script result."""
    return ScriptResult(ERROR, make_gist(f"{type(error).__name__}: {error}"), "")
