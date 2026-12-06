"""Where the `ea` verbs come from: every command module declares its own.

A command module is `ea.<name>_cli` (or, in `ea.memory`, `cli` and `cli_<concern>`). It
may define either of two things beside its commands:

- `register(app)`: adds its verbs to the `ea` app.
- `MAY`: a list of the agent-allowed verbs it adds, in the words `ea whoami` prints
  (`"task create|list"`: a group, then its verbs, or one bare verb).

`ea.cli` calls `register_all` and `ea.agent_api` calls `agent_may`; both find the modules
by their names, so a new command module is one new file and no edit to a shared list.
"""

import importlib
import pkgutil
from functools import cache
from types import ModuleType

import typer

import ea
import ea.memory

_PACKAGES = (ea, ea.memory)


def _is_command_module(package: ModuleType, name: str) -> bool:
    if package is ea.memory:
        return name == "cli" or name.startswith("cli_")
    return name.endswith("_cli")


@cache
def command_modules() -> tuple[ModuleType, ...]:
    """Every command module, imported, in a fixed order (by dotted name)."""
    names = sorted(
        f"{package.__name__}.{info.name}"
        for package in _PACKAGES
        for info in pkgutil.iter_modules(package.__path__)
        if _is_command_module(package, info.name)
    )
    return tuple(importlib.import_module(name) for name in names)


def register_all(app: typer.Typer) -> None:
    """Let every command module that has a `register` add its verbs to `app`."""
    for module in command_modules():
        register = getattr(module, "register", None)
        if register is not None:
            register(app)


def agent_may() -> list[str]:
    """What an agent may run: every command module's `MAY`, joined."""
    return [
        entry for module in command_modules() for entry in getattr(module, "MAY", [])
    ]
