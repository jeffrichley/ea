"""The catalogue of hooks an agent's home may name in its settings.

A home's `.claude/settings.json` names only hooks from here, and each one has a test
(the file under `tests/` that exercises it). The Assistant's home carries `notices`,
which injects the thread's pending notices at the chat session's next turn.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class HookSpec:
    """One hook ea ships."""

    event: str  # the Claude Code event it runs on, e.g. UserPromptSubmit
    command: str  # what Claude Code runs; never carries the agent's identity
    test: str  # the file under `tests/` that tests it


CATALOGUE: dict[str, HookSpec] = {
    "notices": HookSpec(
        event="UserPromptSubmit",
        command="ea hook notices",
        test="test_notices.py",
    ),
}


def settings_hooks(names: list[str]) -> dict[str, list[dict[str, object]]]:
    """The `hooks` object of a home's settings for the named catalogue hooks."""
    hooks: dict[str, list[dict[str, object]]] = {}
    for name in names:
        spec = CATALOGUE[name]
        hooks.setdefault(spec.event, []).append(
            {"hooks": [{"type": "command", "command": spec.command}]}
        )
    return hooks
