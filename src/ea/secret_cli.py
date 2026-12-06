"""`ea secret`: the principal stores secrets; agents see names and their own grants.

`set` is the principal's, run from their terminal with the value typed hidden; a
session (EA_TOKEN set) is refused. `list` and `grants` show names and grants, never a
value: there is no `ea secret get`, and the daemon returns none.
"""

import json
import os
from typing import Any

import typer

from ea import exitcodes
from ea.agent_cli import call, refuse_exit

secret_app = typer.Typer(
    help="Secrets: the principal stores them; agents never see a value.",
    no_args_is_help=True,
)

JSON = typer.Option(False, "--json", help="Print JSON.")
FOR = typer.Option(
    ..., "--for", help="An agent to grant it to; repeat for more. No default."
)


@secret_app.command("set")
def set_secret(
    name: str = typer.Argument(..., help="The secret's name, like mail-pepper."),
    agents: list[str] = FOR,
) -> None:
    """Store a secret, typing its value hidden, and grant it to the named agents."""
    if os.environ.get("EA_TOKEN"):
        refuse_exit(
            "only the principal adds secrets: ask them to run "
            f"`ea secret set {name} --for <agent>`",
            exitcodes.NOT_ALLOWED,
        )
    value = typer.prompt("Value", hide_input=True)
    stored = call(
        "POST",
        "/secrets",
        body={"name": name, "value": value, "agents": agents},
        principal=True,
    )
    typer.echo(f"stored {name}, granted to {', '.join(agents)}")
    if stored["recovery_key"]:
        typer.echo(
            "Keep this recovery key in your password manager. It is shown once and "
            "kept nowhere else; it opens the vault if its key is lost or the vault "
            "is restored on another machine (`ea secret recover`)."
        )
        typer.echo(f"recovery key: {stored['recovery_key']}")


@secret_app.command("recover")
def recover() -> None:
    """Open a vault copied from a backup, with its recovery key typed hidden."""
    if os.environ.get("EA_TOKEN"):
        refuse_exit(
            "only the principal recovers the vault: ask them to run "
            "`ea secret recover`",
            exitcodes.NOT_ALLOWED,
        )
    key = typer.prompt("Recovery key", hide_input=True)
    call("POST", "/secrets/recover", body={"recovery_key": key}, principal=True)
    typer.echo("the vault opens; its key is kept on this machine")


def _secrets() -> list[dict[str, Any]]:
    """Every secret with its grants: all of them for the principal, an agent's own."""
    if os.environ.get("EA_TOKEN"):
        return call("GET", "/agent/secrets")  # type: ignore[no-any-return]
    return call("GET", "/secrets", principal=True)  # type: ignore[no-any-return]


@secret_app.command("list")
def list_secrets(as_json: bool = JSON) -> None:
    """List the secrets' names."""
    names = [s["name"] for s in _secrets()]
    typer.echo(json.dumps(names) if as_json else "\n".join(names))


@secret_app.command("grants")
def grants(as_json: bool = JSON) -> None:
    """Show who may use each secret (an agent sees only its own grants)."""
    granted = {s["name"]: s["agents"] for s in _secrets() if s["agents"]}
    if as_json:
        typer.echo(json.dumps(granted))
        return
    for name, agents in granted.items():
        typer.echo(f"{name}: {', '.join(agents)}")


MAY = ["secret list|grants"]


def register(app: typer.Typer) -> None:
    """Add `secret` to the `ea` app."""
    app.add_typer(secret_app, name="secret")
