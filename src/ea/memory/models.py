"""The plain values a Store hands back, and the words its change log is written in."""

from dataclasses import dataclass
from enum import StrEnum

GIST_MAX = 140
TITLE_MAX = 80
BUILT_IN_ENTITY_KINDS = ("person", "organization", "place", "project", "document")
BUILT_IN_RECORD_KINDS = ("fact", "commitment", "note", "journal entry", "event")


class Action(StrEnum):
    """What a change-log row says happened. Later tickets add theirs here."""

    ADD = "add"
    WRITE = "write"
    KIND_CREATE = "kind_create"
    KIND_OVERRIDE = "kind_override"
    SUPERSEDE = "supersede"
    CONFIRM = "confirm"
    END = "end"
    FORGET = "forget"
    LINK = "link"
    UNLINK = "unlink"
    ALIAS_ADD = "alias add"
    ALIAS_STRICT = "alias strict"
    ALIAS_RM = "alias rm"
    PIN = "pin"
    UNPIN = "unpin"
    MERGE = "merge"
    KIND_DROP = "kind_drop"


@dataclass(frozen=True)
class Entity:
    """A thing an agent tracks: a person, place, project, document..."""

    id: int
    kind: str
    name: str
    gist: str
    source: str
    path: str | None
    created_at: str
    last_confirmed: str

    @property
    def ref(self) -> str:
        """The id an agent types: `e12`."""
        return f"e{self.id}"


@dataclass(frozen=True)
class Record:
    """A typed, dated entry about one or more entities."""

    id: int
    kind: str
    title: str
    body: str
    source: str
    created_at: str
    last_confirmed: str

    @property
    def ref(self) -> str:
        """The id an agent types: `r34`."""
        return f"r{self.id}"
