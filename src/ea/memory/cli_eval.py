"""The `ea eval` verbs: measure recall against labelled queries, and grow the label set.

`ea eval recall` is the principal's tool (`just recall-eval`): it takes a Store file and
a label file by path, so it runs on a synthetic store or on a real one outside the repo.
`propose` and `confirm` are what an agent uses: `propose` lists review items from the
recall log, the agent files each with `ea ask choice`, and the pick's follow-up runs
`confirm`.
"""

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated

import typer

from ea.agent_cli import call
from ea.home import EaHome
from ea.memory import evalset, synthetic
from ea.memory.cli_common import open_store, refusing, require_principal
from ea.memory.errors import Unusable
from ea.memory.evalset import TYPES
from ea.memory.language import adopt_language
from ea.memory.proposals import propose
from ea.memory.store import MemoryStore

eval_app = typer.Typer(
    help="Measure recall against labelled queries.", no_args_is_help=True
)

LABELS_OPTION = typer.Option(
    "--labels", help="The label file (JSONL); default: the install's own."
)


def default_labels() -> Path:
    """Where this install keeps the labels its agents' confirmed proposals join."""
    return EaHome.from_env().root / "eval" / "recall-labels.jsonl"


@eval_app.command("recall")
def recall_command(
    store: Annotated[Path, typer.Option(help="The Store file to run against.")],
    labels: Annotated[Path, typer.Option(help="The label file (JSONL).")],
    as_json: Annotated[bool, typer.Option("--json", help="Print JSON.")] = False,
) -> None:
    """Report recall@5 per query type (name, typo, paraphrase, date), then the trigger."""
    with refusing():
        require_principal()  # it opens any file by path
        wanted = evalset.load_labels(labels)
        moment: list[datetime | None] = [None]
        opened = MemoryStore.open(
            store,
            lambda: moment[0] or datetime.now(UTC),  # noqa: TID251 -- the real clock
            read_only=True,
        )
        opened.settings = EaHome.from_env().memory_settings("")
        report = evalset.evaluate(opened, wanted, lambda at: moment.__setitem__(0, at))
        opened.close()
    typer.echo(evalset.to_json(report) if as_json else evalset.render(report))


@eval_app.command("synth")
def synth_command(
    store: Annotated[Path, typer.Argument(help="Where to write the synthetic Store.")],
) -> None:
    """Write the synthetic Store the repo's label set is written against."""
    with refusing():
        require_principal()
        if store.exists():
            raise Unusable(f"{store} exists: pick a path that does not")
        built = synthetic.build(store)
        adopt_language(built, "en")
        built.close()
    typer.echo(f"wrote {store}")


@eval_app.command("propose")
def propose_command(
    labels: Annotated[Path | None, LABELS_OPTION] = None,
    as_json: Annotated[bool, typer.Option("--json", help="Print JSON.")] = False,
) -> None:
    """List review items for finds that found what the auto-recall missed.

    File each with `ea ask choice "<question>" --option ... --recommend <n>`; the pick's
    option names the `ea eval confirm` that adds the label.
    """
    with refusing():
        store, _actor = open_store(write=False)
        followups = call("GET", "/agent/recall/followups")
        target = labels or default_labels()
        known = evalset.load_labels(target) if target.exists() else []
        items = propose(store, followups, known)
        store.close()
    for item in items:
        item.pop("label")
    if as_json:
        typer.echo(json.dumps({"review": items}))
        return
    typer.echo(f"{len(items)} to review")
    for item in items:
        typer.echo(f"- {item['question']}")


@eval_app.command("confirm")
def confirm_command(
    query: Annotated[str, typer.Option(help="The text that was asked.")],
    kind: Annotated[str, typer.Option("--type", help=f"One of {', '.join(TYPES)}.")],
    expect: Annotated[
        list[str], typer.Option(help="An id (e3, r12) that should come back; repeat.")
    ],
    as_of: Annotated[
        str | None, typer.Option(help="When it was asked, for relative dates.")
    ] = None,
    labels: Annotated[Path | None, LABELS_OPTION] = None,
) -> None:
    """Add a confirmed label to the eval set."""
    with refusing():
        label = evalset.parse_label(
            {"query": query, "type": kind, "expected": expect, "as_of": as_of},
            "label",
        )
        target = labels or default_labels()
        added = evalset.append_label(target, label)
    typer.echo(f"{'added to' if added else 'already in'} {target}")


MAY = ["eval propose|confirm"]


def register(app: typer.Typer) -> None:
    """Add `eval` to the `ea` app."""
    app.add_typer(eval_app, name="eval")
