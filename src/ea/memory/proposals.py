"""Proposed eval labels, from the one strong signal the recall log holds.

When an agent ran `ea find` right after an auto-recall and found cards the injection had
not carried, that recall missed something the agent needed: the message, and what the
find turned up, make a label. `propose` returns each as a review item (a question and
options, like `ea hygiene run`), which the agent files with `ea ask choice`; the pick
names `ea eval confirm`, which appends the label to the eval set.

Not used: a principal's correction. Nothing ties a correction (a supersede, an end) to
the message whose recall should have carried the fact, so it is not a cheap signal.
"""

import shlex
from datetime import datetime
from typing import Any

from ea.memory.dates import find_dates
from ea.memory.evalset import TYPES, Label
from ea.memory.recall import Context, recall
from ea.memory.store import MemoryStore

PROPOSAL_MAX = 8  # per run: the rest come next time
FOUND_MAX = 3  # the follow-up's best hits that become the expected ids
SKIP = "Skip | add nothing"


def _guess_type(store: MemoryStore, message: str, as_of: str) -> str:
    """The query type a miss most likely is: a date phrase, else a paraphrase.

    A name or a typo of one is matched by the first layers of recall, so a message
    those layers missed is a paraphrase unless it holds a date.
    """
    ranges, _ = find_dates(message, datetime.fromisoformat(as_of), store.language)
    return "date" if ranges else "paraphrase"


def propose(
    store: MemoryStore, followups: list[dict[str, Any]], known: list[Label]
) -> list[dict[str, Any]]:
    """Review items for follow-up finds that found what the injection missed.

    `followups` are the agent's own turns the daemon logged (`GET /agent/recall/followups`).
    Skips a message that already has a label, and a follow-up that found nothing new.
    Each item is `{question, options ("label | detail"), recommend}`; `label` holds the
    proposed label for a script.
    """
    seen = {label.query for label in known}
    items: list[dict[str, Any]] = []
    for turn in followups:
        message, injected, at, query = (
            turn[key] for key in ("message", "injected", "at", "query")
        )
        if message in seen:
            continue
        hits = recall(store, query, context=Context(), limit=FOUND_MAX)
        found = [hit for hit in hits if hit.ref not in injected]
        if not found:
            continue
        seen.add(message)
        items.append(_item(store, message, at, [h.ref for h in found], found))
        if len(items) == PROPOSAL_MAX:
            break
    return items


def _item(
    store: MemoryStore, message: str, at: str, refs: list[str], found: list[Any]
) -> dict[str, Any]:
    guess = _guess_type(store, message, at)
    names = ", ".join(f"{hit.ref} {hit.name}" for hit in found)
    options = []
    for kind in TYPES:
        command = (
            f"ea eval confirm --query {shlex.quote(message)} --type {kind}"
            f" --as-of {shlex.quote(at)}" + "".join(f" --expect {ref}" for ref in refs)
        )
        options.append(f"Add as {kind} | {command}")
    options.append(SKIP)
    return {
        "category": "recall label",
        "question": (
            f"Recall did not bring up {names} for: {message[:200]!r}. "
            "Add it to the eval set, and as what kind of query?"
        ),
        "options": options,
        "recommend": TYPES.index(guess) + 1,
        "label": Label(message, guess, tuple(refs), at).to_json(),
    }
