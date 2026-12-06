"""What a Store refuses.

Raised by the domain functions, turned into an exit code and one line on stderr only
by the CLI layer (`ea.memory.cli_common.refusing`).
"""

from ea import exitcodes


class MemoryRefusal(Exception):  # noqa: N818 -- a refusal is the domain word, not an error
    """A refusal: an exit code from `ea.exitcodes` and one line naming the next command."""

    code = exitcodes.FAILED

    def __init__(self, message: str) -> None:
        """Refuse with `message`: one line, naming what to run or give instead."""
        super().__init__(message)
        self.message = message


class Unusable(MemoryRefusal):
    """A missing or malformed argument (exit 2)."""

    code = exitcodes.USAGE


class UnknownThing(MemoryRefusal):
    """A kind, entity or id that does not exist (exit 1)."""

    code = exitcodes.FAILED


class NeedsDecision(MemoryRefusal):
    """Two things could be meant: the agent decides (exit 3)."""

    code = exitcodes.NEEDS_DECISION


class NotAllowed(MemoryRefusal):
    """The caller may not do this (exit 4)."""

    code = exitcodes.NOT_ALLOWED
