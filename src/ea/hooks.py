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
    matcher: str | None = (
        None  # which starts/tools it fires on (e.g. `startup|compact`)
    )


CATALOGUE: dict[str, HookSpec] = {
    "notices": HookSpec(
        event="UserPromptSubmit",
        command="ea hook notices",
        test="test_notices.py",
    ),
    "guard": HookSpec(
        event="PreToolUse",
        command="ea hook guard",
        test="test_home_guards.py",
        matcher="Write|Edit|MultiEdit|NotebookEdit",
    ),
    "precompact": HookSpec(
        event="PreCompact",
        command="ea hook precompact",
        test="test_memory_skill.py",
    ),
    "index": HookSpec(
        event="SessionStart",
        command="ea hook index",
        test="test_memory_index.py",
        matcher="startup|compact",
    ),
    "recall": HookSpec(
        event="UserPromptSubmit",
        command="ea hook recall",
        test="test_memory_recall_hook.py",
    ),
}

# What the Assistant's home names, in order. A ticket that ships a hook appends its
# catalogue key here and nowhere else; `ea setup` merges them into existing homes.
HOME_HOOKS = ["notices", "guard", "precompact", "index", "recall"]


def settings_hooks(names: list[str]) -> dict[str, list[dict[str, object]]]:
    """The `hooks` object of a home's settings for the named catalogue hooks."""
    hooks: dict[str, list[dict[str, object]]] = {}
    for name in names:
        spec = CATALOGUE[name]
        entry: dict[str, object] = {
            "hooks": [{"type": "command", "command": spec.command}]
        }
        if spec.matcher is not None:
            entry["matcher"] = spec.matcher
        hooks.setdefault(spec.event, []).append(entry)
    return hooks
