"""One search result, shared by `ea find` and recall matching."""

from dataclasses import dataclass

HIT_MAX = 10
HIT_CHARS = 150


@dataclass(frozen=True)
class Hit:
    """One search result: what it is and the words around the match.

    `via` is how it matched (`name`, `alias`, `part` of a name, `typo`, `date` or
    `keyword`); `ambiguous` is set when other entities matched the same words, so a
    caller injecting it knows to show them side by side.
    """

    ref: str
    type: str
    kind: str
    name: str
    snippet: str
    score: float
    via: str = "keyword"
    ambiguous: bool = False

    @property
    def text(self) -> str:
        """The hit as one line of at most `HIT_CHARS` characters."""
        line = f"{self.ref} {self.kind}: {self.name}"
        if self.snippet:
            line += f" - {self.snippet}"
        line = " ".join(line.split())
        return line if len(line) <= HIT_CHARS else line[: HIT_CHARS - 1] + "…"
