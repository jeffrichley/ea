"""`ea feature`: which optional parts of ea are on.

`on` and `off` are the principal's, from their terminal: a session (EA_TOKEN set) gets
exit 3 and is told to ask. `list` and `log` are open to everyone.
"""

import json
import os

import typer

from ea import exitcodes
from ea.agent_cli import call, refuse_exit

feature_app = typer.Typer(
    help="Features: mail, calendar, drive and offsite-backup, on or off.",
    no_args_is_help=True,
)

JSON = typer.Option(False, "--json", help="Print JSON.")


def _flip(name: str, verb: str) -> None:
    if os.environ.get("EA_TOKEN"):
        refuse_exit(
            f"only the principal turns features on or off: ask them to run "
            f"`ea feature {verb} {name}`",
            exitcodes.NEEDS_DECISION,
        )
    state = call("POST", f"/features/{name}/{verb}", principal=True)
    suffix = f": {state['missing']}" if state["missing"] else ""
    typer.echo(f"{name} is {state['state']}{suffix}")


@feature_app.command("on")
def on(
    name: str = typer.Argument(..., help="mail, calendar, drive, offsite-backup."),
) -> None:
    """Turn a feature on; it stays pending, naming the step, until it is connected."""
    _flip(name, "on")


@feature_app.command("off")
def off(name: str = typer.Argument(..., help="The feature to turn off.")) -> None:
    """Turn a feature off: its verbs and routines pause; nothing is deleted."""
    _flip(name, "off")


@feature_app.command("list")
def list_features(as_json: bool = JSON) -> None:
    """Show each feature as off, pending (with its missing step) or on."""
    states = call("GET", "/features", principal=not os.environ.get("EA_TOKEN"))
    if as_json:
        typer.echo(json.dumps(states))
        return
    for f in states:
        suffix = f" ({f['missing']})" if f["missing"] else ""
        typer.echo(f"{f['name']}: {f['state']}{suffix}")


@feature_app.command("log")
def log(as_json: bool = JSON) -> None:
    """Show every flip: which feature, to what, by whom, when."""
    flips = call("GET", "/features/log", principal=not os.environ.get("EA_TOKEN"))
    if as_json:
        typer.echo(json.dumps(flips))
        return
    for f in flips:
        typer.echo(f"{f['at']} {f['feature']} {f['state']} by {f['by']}")


MAY = ["feature list"]


def register(app: typer.Typer) -> None:
    """Add `feature` to the `ea` app."""
    app.add_typer(feature_app, name="feature")
