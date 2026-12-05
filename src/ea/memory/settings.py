"""Memory's install settings: the `memory` key of the install's `settings.json`.

```json
{"memory": {"index": {"weights": {"links": 1.0, "due": 2.0, "pin": 10.0}},
            "agents": {"pepper": {"index": {"weights": {"pin": 5}}}}}}
```

`memory.agents.<agent>` is deep-merged over the install-level `memory`, and a missing
key keeps its default. One frozen dataclass per sub-section (`index` here); a ticket that
adds a sub-section adds a dataclass and one field to `MemorySettings`, and one line to
`from_raw`.
"""

from dataclasses import dataclass, field, fields
from typing import Any


@dataclass(frozen=True)
class IndexSettings:
    """How `ea index` ranks entities: `ln(1 + sum age^-0.5)` plus these weights."""

    links: float = 1.0  # times ln(1 + live link degree)
    due: float = 2.0  # an open commitment due within `due_days` (or overdue)
    due_days: int = 14
    pin: float = 10.0  # a pinned entity
    days: int = 10  # how many of the latest write and confirm days count


@dataclass(frozen=True)
class RecallSettings:
    """How recall matches and how much it may inject.

    `chars`, `cards` and `timeout_ms` are the auto-recall budgets; `typo_threshold` is
    the least similarity (0 to 1) at which an unknown word counts as a misspelt name;
    `common_zipf` is the word frequency (Zipf scale, English "will" is about 6.4) from
    which a one-word name or alias counts as a common word; `common_words` adds words
    to that set; `log_days` is how long the recall log is kept.
    """

    chars: int = 1500
    cards: int = 5
    timeout_ms: int = 200
    typo_threshold: float = 0.8
    common_zipf: float = 5.0
    common_words: tuple[str, ...] = ()
    log_days: int = 90


@dataclass(frozen=True)
class MemorySettings:
    """Everything the memory verbs read from settings, with its defaults."""

    index: IndexSettings = field(default_factory=IndexSettings)
    language: str = "en"  # the install's language: stemming and stopwords
    recall: RecallSettings = field(default_factory=RecallSettings)

    @classmethod
    def from_raw(cls, raw: dict[str, Any], agent: str) -> "MemorySettings":
        """Settings for `agent` from the parsed `settings.json` object."""
        memory = raw.get("memory", {})
        merged = _merge(
            {k: v for k, v in memory.items() if k != "agents"},
            memory.get("agents", {}).get(agent, {}),
        )
        return cls(
            index=_section(IndexSettings, _flat_index(merged.get("index", {}))),
            language=str(merged.get("language", cls.language)),
            recall=_section(RecallSettings, merged.get("recall", {})),
        )


def _flat_index(raw: dict[str, Any]) -> dict[str, Any]:
    """`index.weights.{links,due,pin}` is where the weights live; the rest sit beside."""
    flat = {k: v for k, v in raw.items() if k != "weights"}
    flat.update(raw.get("weights", {}))
    return flat


def _merge(base: dict[str, Any], over: dict[str, Any]) -> dict[str, Any]:
    out = dict(base)
    for key, value in over.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _merge(out[key], value)
        else:
            out[key] = value
    return out


def _section[T](cls: type[T], raw: dict[str, Any]) -> T:
    """`cls` built from the keys of `raw` it knows, each cast to its default's type."""
    defaults = cls()
    known = {f.name for f in fields(defaults)}  # type: ignore[arg-type]  # `cls()` is a dataclass instance; `T` is not bound to one
    return cls(
        **{
            key: type(getattr(defaults, key))(value)
            for key, value in raw.items()
            if key in known
        }
    )
