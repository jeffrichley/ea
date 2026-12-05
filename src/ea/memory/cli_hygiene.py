"""The `ea hygiene` verbs: the weekly run, and the two actions a review answer can name."""

import json
from typing import Annotated

import typer

from ea.memory.cli_common import open_store, refusing
from ea.memory.hygiene import drop_kind, merge_refs, run_hygiene

hygiene_app = typer.Typer(help="Keep the Store tidy; the weekly routine runs `run`.")


@hygiene_app.command("run")
def run_command(
    as_json: Annotated[bool, typer.Option("--json", help="Print JSON.")] = False,
) -> None:
    """Merge exact duplicates, flag stale records, maintain the file; list review items."""
    with refusing():
        store, actor = open_store(write=True)
        report = run_hygiene(store, actor)
    if as_json:
        typer.echo(json.dumps(report))
        return
    typer.echo(
        f"merged {len(report['merged'])}, flagged {len(report['flagged'])} stale,"
        f" {len(report['review'])} to review"
    )
    for item in report["review"]:
        typer.echo(f"- {item['category']}: {item['question']}")


@hygiene_app.command("merge")
def merge_command(
    keep: Annotated[str, typer.Argument(help="The record (r3) that stays.")],
    drop: Annotated[str, typer.Argument(help="The record (r4) folded into it.")],
) -> None:
    """Merge two current records: the first supersedes the second, and it is logged."""
    with refusing():
        store, actor = open_store(write=True)
        merge_refs(store, keep, drop, actor)
    typer.echo(f"{drop} merged into {keep}")


@hygiene_app.command("drop-kind")
def drop_kind_command(
    name: Annotated[str, typer.Argument(help="An agent-made kind nothing uses.")],
) -> None:
    """Remove a kind that nothing uses."""
    with refusing():
        store, actor = open_store(write=True)
        drop_kind(store, name, actor)
    typer.echo(f"dropped kind {name}")


def register(app: typer.Typer) -> None:
    """Add `hygiene` to the `ea` app."""
    app.add_typer(hygiene_app, name="hygiene")
