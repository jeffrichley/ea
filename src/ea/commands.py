"""Where the `ea` verbs come from: every command module declares its own.

A command module is `ea.<name>_cli` (or, in `ea.memory`, `cli` and `cli_<concern>`). It
may define either of two things beside its commands:

- `register(app)`: adds its verbs to the `ea` app.
- `FEATURE`: the feature (`ea.features`) its verbs belong to, like `"mail"`. While that
  feature is not on, `ea --help` and `ea whoami` leave the module's verbs out and the
  daemon refuses them (exit 4).
- `MAY`: a list of the agent-allowed verbs it adds, in the words `ea whoami` prints
  (`"task create|list"`: a group, then its verbs, or one bare verb).

`ea.cli` calls `register_all` and `ea.agent_api` calls `agent_may`; both find the modules
by their names, so a new command module is one new file and no edit to a shared list.
"""

import importlib
import os
import pkgutil
from functools import cache
from types import ModuleType

import httpx
import typer
from typer._click.core import Context
from typer.core import TyperGroup

import ea
import ea.memory
from ea.home import EaHome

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


# Command name -> the feature it belongs to, filled by `register_all`.
FEATURE_COMMANDS: dict[str, str] = {}


def _names(app: typer.Typer) -> set[str]:
    groups = {g.name for g in app.registered_groups if g.name}
    commands = {
        c.name or (c.callback.__name__ if c.callback else "")
        for c in app.registered_commands
    }
    return groups | commands


def register_all(app: typer.Typer) -> None:
    """Let every command module that has a `register` add its verbs to `app`."""
    for module in command_modules():
        register = getattr(module, "register", None)
        if register is None:
            continue
        before = _names(app)
        register(app)
        feature = getattr(module, "FEATURE", None)
        if feature is not None:
            for name in _names(app) - before:
                FEATURE_COMMANDS[name] = feature


def agent_may(off: set[str] | frozenset[str] = frozenset()) -> list[str]:
    """What an agent may run: every command module's `MAY`, joined.

    A module whose `FEATURE` is in `off` adds nothing.
    """
    return [
        entry
        for module in command_modules()
        if getattr(module, "FEATURE", None) not in off
        for entry in getattr(module, "MAY", [])
    ]


def features_not_on() -> set[str]:
    """The features that are not on, asked of the running daemon; none if unreachable.

    For `--help`, which must still work with no daemon, so it never fails or waits long.
    """
    url = os.environ.get("EA_URL")
    if not url:
        try:
            state = EaHome.from_env().running()
        except OSError:
            return set()
        url = state.url if state else ""
    if not url:
        return set()
    try:
        response = httpx.get(f"{url.rstrip('/')}/features", timeout=1.0)
        response.raise_for_status()
        return {f["name"] for f in response.json() if f["state"] != "on"}
    except (httpx.HTTPError, ValueError, KeyError):
        return set()


class FeatureGroup(TyperGroup):
    """The `ea` group, listing no command of a feature that is not on.

    A hidden command still runs: the daemon refuses it, naming the next step.
    """

    def list_commands(self, ctx: Context) -> list[str]:
        """Command names, without those of features that are not on."""
        names = super().list_commands(ctx)
        if not any(n in FEATURE_COMMANDS for n in names):
            return names
        off = features_not_on()
        return [n for n in names if FEATURE_COMMANDS.get(n) not in off]
