"""`ea secret`: the principal stores secrets; agents see names and their own grants.

`set` is the principal's, run from their terminal with the value typed hidden; a
session (EA_TOKEN set) is refused. `list` and `grants` show names and grants, never a
value: there is no `ea secret get`, and the daemon returns none.
"""

import json
import os
import re
import shutil
import tempfile
from pathlib import Path
from typing import Any

import typer

from ea import exitcodes
from ea.agent_cli import call, refuse_exit
from ea.keepass import Entry, KeepassError, read_entries

secret_app = typer.Typer(
    help="Secrets: the principal stores them; agents never see a value.",
    no_args_is_help=True,
)

JSON = typer.Option(False, "--json", help="Print JSON.")
KEEPASS_FILE = typer.Argument(
    ..., exists=True, dir_okay=False, readable=True, help="The .kdbx file."
)
FOR = typer.Option(
    ..., "--for", help="An agent to grant it to; repeat for more. No default."
)


def show_recovery_key(stored: dict[str, Any] | None) -> None:
    """Print the recovery key once, when storing a secret made the vault."""
    if stored and stored["recovery_key"]:
        typer.echo(
            "Keep this recovery key in your password manager. It is shown once and "
            "kept nowhere else; it opens the vault if its key is lost or the vault "
            "is restored on another machine (`ea secret recover`)."
        )
        typer.echo(f"recovery key: {stored['recovery_key']}")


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
    show_recovery_key(stored)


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


def _ticked(answer: str, count: int) -> list[int]:
    """Entry numbers (1-based) from "all", or "1,3,5-7"; empty means none."""
    answer = answer.strip().lower()
    if answer == "all":
        return list(range(1, count + 1))
    picked: list[int] = []
    for part in filter(None, (p.strip() for p in answer.split(","))):
        low, _, high = part.partition("-")
        if not (low.isdigit() and (not high or high.isdigit())):
            raise typer.BadParameter(f"{part!r} is not a number or a range")
        picked += range(int(low), int(high or low) + 1)
    if any(n < 1 or n > count for n in picked):
        raise typer.BadParameter(f"pick numbers from 1 to {count}")
    return list(dict.fromkeys(picked))


def _secret_name(title: str, taken: set[str]) -> str:
    """A vault name from an entry's title: lower-case, `-` for anything else."""
    base = re.sub(r"[^a-z0-9._-]+", "-", title.lower()).strip("-.") or "entry"
    name, n = base[:60], 2
    while name in taken:
        name, n = f"{base[:56]}-{n}", n + 1
    taken.add(name)
    return name


@secret_app.command("import-keepass")
def import_keepass(
    file: Path = KEEPASS_FILE,
) -> None:
    """Import entries from a KeePass file: pick by title, name who may use each.

    Works on a temporary copy, so the original is never written. Only titles are shown;
    each ticked entry's password goes to the vault and is never printed.
    """
    if os.environ.get("EA_TOKEN"):
        refuse_exit(
            "only the principal imports secrets: ask them to run "
            "`ea secret import-keepass <file>`",
            exitcodes.NOT_ALLOWED,
        )
    password = typer.prompt("KeePass password", hide_input=True)
    with tempfile.TemporaryDirectory() as scratch:
        copy = Path(scratch) / "copy.kdbx"
        shutil.copyfile(file, copy)
        try:
            entries = read_entries(copy.read_bytes(), password)
        except KeepassError as error:
            refuse_exit(str(error), 1)
    if not entries:
        typer.echo("no entries with a password")
        return
    for number, entry in enumerate(entries, 1):
        typer.echo(f"{number:3}  {entry.title}")
    chosen = _ticked(
        typer.prompt("Import which? (numbers like 1,3-5, or all; empty for none)", ""),
        len(entries),
    )
    grants: list[tuple[Entry, list[str]]] = []
    for number in chosen:
        entry = entries[number - 1]
        who = typer.prompt(
            f"Grant {entry.title!r} to which agents (comma-separated)", ""
        )
        grants.append((entry, [a.strip() for a in who.split(",") if a.strip()]))
    taken = {s["name"] for s in _secrets()}
    for entry, agents in grants:
        name = _secret_name(entry.title, taken)
        stored = call(
            "POST",
            "/secrets",
            body={"name": name, "value": entry.password, "agents": agents},
            principal=True,
        )
        typer.echo(f"stored {name}, granted to {', '.join(agents) or 'no one'}")
        show_recovery_key(stored)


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
