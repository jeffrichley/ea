"""`ea feature`: which optional parts of ea are on.

`on` and `off` are the principal's, from their terminal: a session (EA_TOKEN set) gets
exit 3 and is told to ask. `list` and `log` are open to everyone.
"""

import json
import os

import typer

from ea import exitcodes
from ea.agent_cli import call, refuse_exit
from ea.connect_cli import connect_google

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


GOOGLE_FEATURES = ("mail", "calendar", "drive")


def _yes(question: str) -> bool:
    """A yes/no, no by default; no answer at all (a closed stdin) is a no."""
    try:
        return typer.confirm(question, default=False)
    except typer.Abort:
        return False


def offer_features() -> bool:
    """Offer each off feature yes/no; run the connect flow inline for each yes.

    A no leaves the feature off. Returns False when a connect flow failed (the feature
    stays pending, naming its step); nothing here turns a feature off.
    """
    states = {f["name"]: f for f in call("GET", "/features", principal=True)}
    chosen = []
    for name, found in states.items():
        if found["state"] != "off":
            typer.echo(f"{name} is {found['state']}")
        elif _yes(f"Turn on {name}?"):
            call("POST", f"/features/{name}/on", principal=True)
            chosen.append(name)
    ok = True
    if any(name in GOOGLE_FEATURES for name in chosen):
        try:
            connect_google()
        except typer.Exit as flow:
            ok = flow.exit_code == 0
    for f in call("GET", "/features", principal=True):
        if f["name"] in chosen:
            suffix = f": {f['missing']}" if f["missing"] else ""
            typer.echo(f"{f['name']} is {f['state']}{suffix}")
    return ok


@feature_app.command("setup")
def setup_features() -> None:
    """Offer each feature yes/no and connect the ones you want, step by step."""
    if os.environ.get("EA_TOKEN"):
        refuse_exit(
            "only the principal sets features up: ask them to run `ea feature setup`",
            exitcodes.NEEDS_DECISION,
        )
    if not offer_features():
        raise typer.Exit(exitcodes.FAILED)


MAY = ["feature list"]


def register(app: typer.Typer) -> None:
    """Add `feature` to the `ea` app."""
    app.add_typer(feature_app, name="feature")
