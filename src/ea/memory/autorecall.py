"""Auto-recall: the cards injected with a message, within the recall budgets.

`auto_recall` runs the recall matcher on one message and keeps what fits the settings:
at most `cards` cards in `chars` characters, and nothing at all if matching took longer
than `timeout_ms`. The caller owns the process: a hook is a fresh process per message
and a cold recall always takes over a second (it imports `dateparser` and `wordfreq`),
so the daemon, which warms recall once at start, runs this, and the hook only asks it.
"""

import time
from collections.abc import Callable
from dataclasses import dataclass, replace

from ea.memory.errors import Unusable
from ea.memory.hit import Hit
from ea.memory.recall import Context, recall
from ea.memory.settings import RecallSettings
from ea.memory.store import MemoryStore

HEADER = "From your Store, matched to this message (`ea show <ref>` for the rest):"

Matcher = Callable[..., list[Hit]]
Timer = Callable[[], float]  # seconds, only ever subtracted from itself


@dataclass(frozen=True)
class Injection:
    """What to inject: `text` is empty when nothing is, `refs` the cards it holds."""

    text: str = ""
    refs: tuple[str, ...] = ()
    elapsed_ms: int = 0
    ran: bool = False  # recall ran (a message with no words has nothing to recall)


def _fit(hits: list[Hit], settings: RecallSettings) -> Injection:
    """The leading hits that fit `cards` and `chars`, under the header."""
    lines = [HEADER]
    refs: list[str] = []
    for hit in hits[: settings.cards]:
        if sum(len(line) + 1 for line in lines) + len(hit.text) > settings.chars:
            break
        lines.append(hit.text)
        refs.append(hit.ref)
    return Injection("\n".join(lines), tuple(refs)) if refs else Injection()


def auto_recall(
    store: MemoryStore,
    message: str,
    *,
    context: Context = Context(),  # noqa: B008 -- frozen, so shared safely
    matcher: Matcher = recall,
    timer: Timer = time.perf_counter,
) -> Injection:
    """The cards for `message`, or an empty `Injection` if none match or it was slow.

    A message with no words has nothing to recall. A match that took longer than the
    settings' `timeout_ms` is dropped: late context is worse than none.
    """
    settings = store.settings.recall
    started = timer()
    try:
        hits = matcher(
            store, message, history=False, context=context, limit=settings.cards
        )
    except Unusable:
        return Injection()  # ran stays False: nothing to log
    elapsed_ms = round((timer() - started) * 1000)
    if elapsed_ms > settings.timeout_ms:
        return Injection(elapsed_ms=elapsed_ms, ran=True)
    return replace(_fit(hits, settings), elapsed_ms=elapsed_ms, ran=True)
